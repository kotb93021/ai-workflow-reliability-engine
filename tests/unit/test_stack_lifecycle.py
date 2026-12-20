"""Stack lifecycle and port safety (REL-008 to REL-010). No n8n process is started here."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.n8n_support import WORKFLOW_FILE, stack

# Process identity, netstat listener checks and msvcrt locking are Windows launcher
# facilities. Linux CI records this limitation instead of deleting the tests.
pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows-only stack process identity, netstat and msvcrt lock checks",
)


def test_rel_008_a_reused_pid_does_not_stop_an_unrelated_process(
    tmp_path: Path,
) -> None:
    victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        config = stack.StackConfig(
            runtime_dir=tmp_path / "rt", state_root=tmp_path / "state"
        )
        config.state_dir.mkdir(parents=True)
        observed = stack.observe_process(victim.pid)
        assert observed is not None
        config.pid_file.write_text(
            json.dumps(
                {
                    "awre": {
                        "pid": str(victim.pid),
                        "created": "not-the-recorded-creation-time",
                        "executable": observed["executable"],
                        "command": observed["command"],
                    }
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(stack.StackError, match="does not match"):
            stack.stop_awre(config)
        assert victim.poll() is None
        assert stack.observe_process(victim.pid) is not None
    finally:
        victim.kill()
        victim.wait(timeout=10)


def test_rel_008_a_stale_pid_file_stops_nothing(tmp_path: Path) -> None:
    config = stack.StackConfig(
        runtime_dir=tmp_path / "rt", state_root=tmp_path / "state"
    )
    config.state_dir.mkdir(parents=True)
    config.pid_file.write_text(json.dumps({"n8n": {"pid": "999999"}}), encoding="utf-8")
    stack.stop_n8n(config)
    assert json.loads(config.pid_file.read_text(encoding="utf-8")) == {}


def test_rel_009_an_occupied_port_is_rejected_and_the_listener_stays_up() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        with pytest.raises(stack.StackError, match="already in use"):
            stack.require_free_port(port, "test")
        # require_free_port probes by connecting, and that probe can fill a listen backlog of 1.
        # The listener itself must still be open; nothing was closed or killed.
        assert holder.fileno() != -1
        assert any(
            address.endswith(f":{port}") for address in stack.listening_on_port(port)
        )


def test_rel_010_an_alternate_port_is_written_only_into_the_local_import(
    tmp_path: Path,
) -> None:
    config = stack.StackConfig(
        runtime_dir=tmp_path / "rt",
        state_root=tmp_path / "state",
        awre_port=18000,
        n8n_port=18010,
    )
    copied = stack.materialize_workflow(config, WORKFLOW_FILE)
    exported = json.loads(WORKFLOW_FILE.read_text(encoding="utf-8"))
    imported = json.loads(copied.read_text(encoding="utf-8"))
    exported_url = next(
        node["parameters"]["url"]
        for node in exported["nodes"]
        if node["name"] == "Forward Documents to AWRE"
    )
    imported_url = next(
        node["parameters"]["url"]
        for node in imported["nodes"]
        if node["name"] == "Forward Documents to AWRE"
    )
    assert exported_url == "http://127.0.0.1:8000/api/v1/workflows"
    assert imported_url == "http://127.0.0.1:18000/api/v1/workflows"
    assert "18000" not in WORKFLOW_FILE.read_text(encoding="utf-8")


def test_rel_010_an_unsupported_port_is_rejected(tmp_path: Path) -> None:
    config = stack.StackConfig(
        runtime_dir=tmp_path / "rt", state_root=tmp_path / "state", awre_port=80
    )
    with pytest.raises(stack.StackError, match="1024"):
        stack.validate_ports(config)
    same = stack.StackConfig(
        runtime_dir=tmp_path / "rt",
        state_root=tmp_path / "state",
        awre_port=18010,
        n8n_port=18010,
    )
    with pytest.raises(stack.StackError, match="different ports"):
        stack.validate_ports(same)


def test_rel_010_the_stack_lock_rejects_a_concurrent_holder(tmp_path: Path) -> None:
    config = stack.StackConfig(
        runtime_dir=tmp_path / "rt", state_root=tmp_path / "state"
    )
    with stack._StackLock(config):
        with pytest.raises(stack.StackError, match="stack lock"):
            with stack._StackLock(config):
                raise AssertionError("the second lock must not be acquired")
    time.sleep(0.05)
    with stack._StackLock(config):
        pass
