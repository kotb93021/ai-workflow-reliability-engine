"""Isolated local stack for the AWRE + n8n integration (Day 003 Task 003, Day 004 Task 001).

Starts and stops, on this machine only:

* AWRE (``python -m awre.api``) in offline, simulated mode, bound to 127.0.0.1
* the pinned n8n installed by ``scripts/install_local_n8n.ps1``, bound to 127.0.0.1

Both child processes receive a *minimal, explicit* environment. Nothing from the parent
environment is passed on except what is listed here, so no ``GEMINI_*`` or other credential can
reach either process, and ``USERPROFILE`` / ``HOME`` are redirected into the runtime directory so n8n
can never touch a personal ``~/.n8n`` instance.

Only processes recorded in ``<runtime>/stack/pids.json`` are ever stopped, and only after the
recorded process identity still matches. An occupied port is an explicit error; nothing else is
terminated. A workflow update never deletes the n8n data directory.

Usage (normally through ``scripts/start_local_stack.ps1``)::

    python integrations/n8n/stack.py start [--awre-port 8000] [--n8n-port 5678]
    python integrations/n8n/stack.py start --awre-only
    python integrations/n8n/stack.py status
    python integrations/n8n/stack.py stop
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if sys.platform == "win32":
    import msvcrt

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_FILE = (
    REPO_ROOT / "integrations" / "n8n" / "workflows" / "awre-document-processing.json"
)
WEBHOOK_PATH = "/webhook/awre-submit"
LOOPBACK = "127.0.0.1"
DEFAULT_AWRE_PORT = 8000
DEFAULT_N8N_PORT = 5678

#: n8n request bounds (MiB). n8n accepts only whole MiB, so these cannot equal AWRE's exact
#: byte limits (1 MiB per file, 2 MiB + 16 KiB per body). 2 MiB per file and 3 MiB per payload
#: bound what n8n buffers and still leave room for the workflow to reject a file that is over
#: AWRE's 1 MiB limit with the automation envelope. AWRE remains the authoritative check.
N8N_PAYLOAD_SIZE_MAX_MIB = 3
N8N_FORMDATA_FILE_SIZE_MAX_MIB = 2
TRUSTED_AWRE_URL = "http://127.0.0.1:8000/api/v1/workflows"
WORKFLOW_NAME = "AWRE Document Processing"
_PROCESS_MARKERS = {"awre": "awre.api", "n8n": "n8n"}

#: Nodes that run commands or touch the local filesystem are removed from the instance.
EXCLUDED_NODES = [
    "n8n-nodes-base.executeCommand",
    "n8n-nodes-base.ssh",
    "n8n-nodes-base.readWriteFile",
    "n8n-nodes-base.localFileTrigger",
    "n8n-nodes-base.readBinaryFiles",
    "n8n-nodes-base.writeBinaryFile",
]


class StackError(RuntimeError):
    """A condition the operator must resolve. Messages never contain secrets."""


@dataclass
class StackConfig:
    runtime_dir: Path = REPO_ROOT / "runtime" / "n8n"
    awre_port: int = DEFAULT_AWRE_PORT
    n8n_port: int = DEFAULT_N8N_PORT
    awre_database: Path | None = None
    awre_max_file_bytes: int | None = None
    state_root: Path | None = None
    state_dir: Path = field(init=False)
    n8n_data_dir: Path = field(init=False)

    def __post_init__(self) -> None:
        self.state_dir = (
            self.state_root
            if self.state_root is not None
            else self.runtime_dir / "stack"
        )
        self.n8n_data_dir = self.state_dir / "n8n-data"
        if self.awre_database is None:
            self.awre_database = self.state_dir / "awre-stack.db"

    @property
    def node_exe(self) -> Path:
        return self.runtime_dir / "node" / "node.exe"

    @property
    def n8n_bin(self) -> Path:
        return self.runtime_dir / "app" / "node_modules" / "n8n" / "bin" / "n8n"

    @property
    def pid_file(self) -> Path:
        return self.state_dir / "pids.json"

    @property
    def awre_url(self) -> str:
        return f"http://{LOOPBACK}:{self.awre_port}"

    @property
    def n8n_url(self) -> str:
        return f"http://{LOOPBACK}:{self.n8n_port}"

    @property
    def webhook_url(self) -> str:
        return f"{self.n8n_url}{WEBHOOK_PATH}"

    @property
    def broker_port(self) -> int:
        """Task-broker port. n8n defaults to 5679, which collides when two local instances run."""

        return self.n8n_port + 1

    @property
    def lock_file(self) -> Path:
        return self.state_dir / "launcher.lock"

    @property
    def workflow_marker(self) -> Path:
        return self.state_dir / "imported-workflow.sha256"

    @property
    def update_flag(self) -> Path:
        return self.state_dir / "workflow-update.in-progress"

    @property
    def materialized_workflow(self) -> Path:
        return self.state_dir / "imported-workflow.json"


def validate_ports(config: StackConfig) -> None:
    ports = {
        "AWRE": config.awre_port,
        "n8n": config.n8n_port,
        "n8n task broker": config.broker_port,
    }
    for name, port in ports.items():
        if (
            isinstance(port, bool)
            or not isinstance(port, int)
            or port < 1024
            or port > 65535
        ):
            raise StackError(f"{name} port must be an integer from 1024 to 65535")
    if len(set(ports.values())) != 3:
        raise StackError(
            "AWRE, n8n and the n8n task broker must use three different ports"
        )


# --------------------------------------------------------------------------- prerequisites


def installed_versions(config: StackConfig) -> dict[str, str]:
    path = config.runtime_dir / "versions.json"
    if not path.is_file():
        raise StackError(
            "n8n is not installed. Run: powershell -ExecutionPolicy Bypass -File scripts\\install_local_n8n.ps1"
        )
    versions: dict[str, str] = json.loads(path.read_text(encoding="utf-8-sig"))
    return versions


def check_api_prerequisites() -> None:
    """Required for AWRE and the dashboard. n8n is not required."""

    probe = subprocess.run(
        [sys.executable, "-c", "import fastapi, uvicorn, multipart"],
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        raise StackError(
            'the API dependencies are missing; run: pip install -e ".[api,dev]"'
        )


def check_prerequisites(config: StackConfig) -> dict[str, str]:
    check_api_prerequisites()
    versions = installed_versions(config)
    for path in (config.node_exe, config.n8n_bin):
        if not path.is_file():
            raise StackError(
                f"missing {path.relative_to(REPO_ROOT)}; run scripts\\install_local_n8n.ps1"
            )
    if not WORKFLOW_FILE.is_file():
        raise StackError(f"missing {WORKFLOW_FILE.relative_to(REPO_ROOT)}")
    return versions


# --------------------------------------------------------------------------------- ports


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((LOOPBACK, port)) == 0


def require_free_port(port: int, what: str) -> None:
    if port_in_use(port):
        raise StackError(
            f"port {port} ({what}) is already in use. Stop whatever uses it or choose another port; "
            "this launcher never terminates processes it did not start."
        )


def require_loopback_listener(port: int, what: str) -> None:
    """Refuse a listener that is not bound to loopback. Windows netstat only."""

    if sys.platform != "win32":
        return
    addresses = listening_on_port(port)
    if not addresses:
        raise StackError(f"{what} is not listening on port {port}")
    foreign = [
        address for address in addresses if not address.startswith(f"{LOOPBACK}:")
    ]
    if foreign:
        raise StackError(
            f"{what} is listening on {', '.join(foreign)}; this launcher requires {LOOPBACK} only"
        )


# ------------------------------------------------------------------------- environments


def _system_environment() -> dict[str, str]:
    """The few Windows variables a child process needs. Nothing else is inherited."""

    keep = (
        "SystemRoot",
        "SYSTEMROOT",
        "windir",
        "ComSpec",
        "PATHEXT",
        "OS",
        "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS",
    )
    return {key: os.environ[key] for key in keep if key in os.environ}


def awre_environment(config: StackConfig) -> dict[str, str]:
    assert config.awre_database is not None
    env = _system_environment()
    temp = config.state_dir / "tmp-awre"
    temp.mkdir(parents=True, exist_ok=True)
    env.update(
        {
            "PATH": os.environ.get("SystemRoot", r"C:\Windows") + r"\System32",
            "TEMP": str(temp),
            "TMP": str(temp),
            "PYTHONUTF8": "1",
            "AWRE_API_MODE": "offline",
            "AWRE_API_DATABASE_PATH": str(config.awre_database),
            # A file that does not exist: the offline API never reads .env, and this guarantees it.
            "AWRE_ENV_FILE": str(config.state_dir / "no-such.env"),
        }
    )
    if config.awre_max_file_bytes is not None:
        env["AWRE_MAX_FILE_BYTES"] = str(config.awre_max_file_bytes)
    return env


def n8n_environment(config: StackConfig) -> dict[str, str]:
    home = config.state_dir / "home"
    for sub in ("", "AppData", "AppData/Roaming", "AppData/Local", "tmp"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    config.n8n_data_dir.mkdir(parents=True, exist_ok=True)
    env = _system_environment()
    system32 = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32"
    env.update(
        {
            "PATH": f"{config.node_exe.parent};{system32}",
            "USERPROFILE": str(home),
            "HOME": str(home),
            "APPDATA": str(home / "AppData" / "Roaming"),
            "LOCALAPPDATA": str(home / "AppData" / "Local"),
            "TEMP": str(home / "tmp"),
            "TMP": str(home / "tmp"),
            "N8N_USER_FOLDER": str(config.n8n_data_dir),
            # loopback only
            "N8N_LISTEN_ADDRESS": LOOPBACK,
            "N8N_HOST": LOOPBACK,
            "N8N_PORT": str(config.n8n_port),
            "N8N_RUNNERS_BROKER_PORT": str(config.broker_port),
            "N8N_RUNNERS_BROKER_LISTEN_ADDRESS": LOOPBACK,
            "N8N_PROTOCOL": "http",
            "N8N_WEBHOOK_URL": f"{config.n8n_url}/",
            "N8N_EDITOR_BASE_URL": f"{config.n8n_url}/",
            "N8N_SECURE_COOKIE": "false",  # plain http on loopback
            # no telemetry, no outbound feature calls
            "N8N_DIAGNOSTICS_ENABLED": "false",
            "N8N_VERSION_NOTIFICATIONS_ENABLED": "false",
            "N8N_TEMPLATES_ENABLED": "false",
            "N8N_HIRING_BANNER_ENABLED": "false",
            "N8N_PERSONALIZATION_ENABLED": "false",
            "N8N_AI_ENABLED": "false",
            "N8N_COMMUNITY_PACKAGES_ENABLED": "false",
            # hardening
            "N8N_BLOCK_ENV_ACCESS_IN_NODE": "true",
            "NODES_EXCLUDE": json.dumps(EXCLUDED_NODES),
            "N8N_PAYLOAD_SIZE_MAX": str(N8N_PAYLOAD_SIZE_MAX_MIB),
            "N8N_FORMDATA_FILE_SIZE_MAX": str(N8N_FORMDATA_FILE_SIZE_MAX_MIB),
            "GENERIC_TIMEZONE": "UTC",
            "N8N_LOG_LEVEL": "info",
            "EXECUTIONS_DATA_SAVE_ON_SUCCESS": "all",
            "EXECUTIONS_DATA_SAVE_ON_ERROR": "all",
            "EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS": "true",
        }
    )
    return env


# ----------------------------------------------------------------------------- processes


def _spawn(
    command: list[str], env: dict[str, str], log: Path, cwd: Path
) -> subprocess.Popen[bytes]:
    log.parent.mkdir(parents=True, exist_ok=True)
    handle = log.open("wb")
    try:
        return subprocess.Popen(
            command,
            cwd=str(cwd),
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP
            if sys.platform == "win32"
            else 0,
        )
    finally:
        handle.close()  # the child keeps its own duplicate of the handle


def _kill_tree(pid: int) -> None:
    """Stop one process we started and its children. Never called for any other pid."""

    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False
        )
    else:  # pragma: no cover - the project targets Windows for this integration
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        return f'"{pid}"' in out.stdout
    try:  # pragma: no cover
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - loopback URLs only
            return bool(200 <= response.status < 300)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait_until(check: Any, what: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.5)
    raise StackError(f"{what} did not become ready within {int(timeout)} seconds")


def run_n8n_cli(
    config: StackConfig, args: list[str], timeout: float = 180
) -> subprocess.CompletedProcess[str]:
    """Run an n8n CLI command with the same restricted environment as the server."""

    return subprocess.run(
        [str(config.node_exe), str(config.n8n_bin), *args],
        env=n8n_environment(config),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def list_workflows(config: StackConfig) -> list[tuple[str, str]]:
    result = run_n8n_cli(config, ["list:workflow"])
    if result.returncode != 0:
        raise StackError(
            "n8n list:workflow failed: "
            + (result.stderr or result.stdout).strip()[-600:]
        )
    rows = []
    for line in result.stdout.splitlines():
        if "|" in line and not line.startswith("["):
            identifier, _, name = line.partition("|")
            rows.append((identifier.strip(), name.strip()))
    return rows


def _require_data_dir_inside_runtime(config: StackConfig) -> Path:
    data_dir = config.n8n_data_dir.resolve()
    runtime = config.runtime_dir.resolve()
    if data_dir != runtime and runtime not in data_dir.parents:
        raise StackError(
            "refusing to modify an n8n data folder outside the runtime directory"
        )
    return data_dir


def materialize_workflow(config: StackConfig, workflow: Path = WORKFLOW_FILE) -> Path:
    """Write the workflow copy that will be imported, with the trusted local AWRE URL.

    The committed export keeps port 8000. An alternate port is applied only to this local copy,
    and only for ``127.0.0.1``. A webhook caller cannot choose the destination.
    """

    validate_ports(config)
    try:
        payload = json.loads(workflow.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise StackError("the workflow file is not valid JSON") from error
    found = 0
    for node in payload.get("nodes", []):
        if node.get("name") == "Forward Documents to AWRE":
            parameters = node.get("parameters") or {}
            if parameters.get("url") != TRUSTED_AWRE_URL:
                raise StackError(
                    "the workflow destination is not the trusted loopback URL"
                )
            parameters["url"] = f"http://{LOOPBACK}:{config.awre_port}/api/v1/workflows"
            found += 1
    if found != 1:
        raise StackError("expected exactly one AWRE forward node")
    config.state_dir.mkdir(parents=True, exist_ok=True)
    target = config.materialized_workflow
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return target


def _workflow_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _backup_n8n_data(config: StackConfig) -> Path | None:
    data_dir = _require_data_dir_inside_runtime(config)
    database = data_dir / ".n8n" / "database.sqlite"
    if not database.is_file():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    destination = config.state_dir / "backups" / stamp
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(data_dir, destination)
    return destination


def _restore_n8n_data(config: StackConfig, backup: Path) -> None:
    data_dir = _require_data_dir_inside_runtime(config)
    if data_dir.exists():
        shutil.rmtree(data_dir)
    shutil.copytree(backup, data_dir)


def _published_forward_url(config: StackConfig, workflow_id: str) -> str:
    output = config.state_dir / "published-check.json"
    exported = run_n8n_cli(
        config,
        ["export:workflow", f"--id={workflow_id}", "--published", f"--output={output}"],
    )
    if exported.returncode != 0:
        raise StackError(
            "n8n export of the published workflow failed: "
            + (exported.stderr or exported.stdout).strip()[-600:]
        )
    raw = json.loads(output.read_text(encoding="utf-8"))
    item = raw[0] if isinstance(raw, list) else raw
    for node in item.get("nodes", []):
        if node.get("name") == "Forward Documents to AWRE":
            return str((node.get("parameters") or {}).get("url"))
    raise StackError("the published workflow has no AWRE forward node")


def import_workflow(config: StackConfig, workflow: Path = WORKFLOW_FILE) -> str:
    """Import the workflow, unpublish any previous publication, then publish the current draft.

    Runs while n8n is stopped. ``import:workflow`` overwrites a workflow with the same id and
    deactivates it. ``publish:workflow`` publishes the current draft. Unpublish first so a
    publication-service setting that refuses to republish an already published workflow cannot
    leave the previous version serving requests. The n8n data directory is not deleted.
    """

    name = json.loads(workflow.read_text(encoding="utf-8"))["name"]
    result = run_n8n_cli(config, ["import:workflow", f"--input={workflow}"])
    if result.returncode != 0:
        raise StackError(
            "n8n import:workflow failed: "
            + (result.stderr or result.stdout).strip()[-600:]
        )
    matches = [
        identifier for identifier, title in list_workflows(config) if title == name
    ]
    if len(matches) != 1:
        raise StackError(
            f"expected exactly one imported workflow named {name!r}, found {len(matches)}"
        )
    unpublished = run_n8n_cli(config, ["unpublish:workflow", f"--id={matches[0]}"])
    if unpublished.returncode != 0:
        # A workflow that was never published can refuse unpublish. Publication is checked next.
        pass
    published = run_n8n_cli(config, ["publish:workflow", f"--id={matches[0]}"])
    if published.returncode != 0:
        raise StackError(
            "n8n publish:workflow failed: "
            + (published.stderr or published.stdout).strip()[-600:]
        )
    expected = f"http://{LOOPBACK}:{config.awre_port}/api/v1/workflows"
    observed = _published_forward_url(config, matches[0])
    if observed != expected:
        raise StackError(
            "the published workflow does not call the trusted local AWRE URL"
        )
    return matches[0]


def prepare_workflow(config: StackConfig, workflow: Path = WORKFLOW_FILE) -> str:
    """Make the isolated n8n hold this workflow, published, without deleting account data.

    The hash marker is not written here. ``confirm_workflow_marker`` writes it only after n8n
    has started and the webhook is registered. A failed import or publication restores the
    backup taken before the update, when a backup exists.
    """

    _require_data_dir_inside_runtime(config)
    materialized = materialize_workflow(config, workflow)
    digest = _workflow_digest(materialized)
    previous = (
        config.workflow_marker.read_text(encoding="utf-8").strip()
        if config.workflow_marker.is_file()
        else None
    )
    if previous == digest and not config.update_flag.is_file():
        matches = [
            identifier
            for identifier, title in list_workflows(config)
            if title == WORKFLOW_NAME
        ]
        if (
            len(matches) == 1
            and _published_forward_url(config, matches[0])
            == f"http://{LOOPBACK}:{config.awre_port}/api/v1/workflows"
        ):
            return matches[0]
    if config.update_flag.is_file():
        backups = (
            sorted((config.state_dir / "backups").glob("*"))
            if (config.state_dir / "backups").is_dir()
            else []
        )
        if backups:
            _restore_n8n_data(config, backups[-1])
    backup = _backup_n8n_data(config)
    config.state_dir.mkdir(parents=True, exist_ok=True)
    config.update_flag.write_text(digest, encoding="utf-8")
    try:
        identifier = import_workflow(config, materialized)
    except StackError:
        if backup is not None:
            _restore_n8n_data(config, backup)
        config.update_flag.unlink(missing_ok=True)
        raise
    config.state_dir.joinpath("pending-workflow.sha256").write_text(
        digest, encoding="utf-8"
    )
    return identifier


def confirm_workflow_marker(config: StackConfig) -> None:
    """Record the imported workflow hash only after runtime verification succeeded."""

    pending = config.state_dir / "pending-workflow.sha256"
    if pending.is_file():
        config.workflow_marker.write_text(
            pending.read_text(encoding="utf-8").strip(), encoding="utf-8"
        )
        pending.unlink()
    config.update_flag.unlink(missing_ok=True)


# --------------------------------------------------------------------------- start / stop


def recorded_pid(config: StackConfig, name: str) -> int | None:
    return _read_pids(config).get(name)


def listening_addresses(pid: int) -> list[str]:
    """Local ``address:port`` pairs that process ``pid`` is listening on (TCP, from ``netstat``)."""

    result = subprocess.run(
        ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, check=False
    )
    found = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if (
            len(parts) >= 5
            and parts[0] == "TCP"
            and parts[3] == "LISTENING"
            and parts[4] == str(pid)
        ):
            found.append(parts[1])
    return sorted(found)


def listening_on_port(port: int) -> list[str]:
    """Every local address that is listening on ``port``, whichever process owns it."""

    result = subprocess.run(
        ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, check=False
    )
    found = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if (
            len(parts) >= 5
            and parts[0] == "TCP"
            and parts[3] == "LISTENING"
            and parts[1].rsplit(":", 1)[-1] == str(port)
        ):
            found.append(parts[1])
    return sorted(found)


def observe_process(pid: int) -> dict[str, str] | None:
    """Return the live process identity, or None when that PID is not running."""

    if pid <= 0:
        return None
    if sys.platform != "win32":  # pragma: no cover - this integration targets Windows
        return None
    script = (
        '$p = Get-CimInstance Win32_Process -Filter "ProcessId='
        + str(int(pid))
        + '"; if ($p) { $p | Select-Object ProcessId,CreationDate,ExecutablePath,CommandLine | ConvertTo-Json -Compress }'
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        check=False,
    )
    text = (result.stdout or "").strip()
    if result.returncode != 0 or text == "":
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    if not isinstance(payload, dict) or int(payload.get("ProcessId", 0)) != pid:
        return None
    return {
        "pid": str(pid),
        "created": str(payload.get("CreationDate") or ""),
        "executable": str(payload.get("ExecutablePath") or ""),
        "command": str(payload.get("CommandLine") or ""),
    }


def _identity_matches(
    name: str, recorded: dict[str, str], observed: dict[str, str]
) -> bool:
    marker = _PROCESS_MARKERS[name]
    if marker not in observed["command"]:
        return False
    if recorded.get("created") and recorded["created"] != observed["created"]:
        return False
    if recorded.get("command") and recorded["command"] != observed["command"]:
        return False
    return True


def _read_records(config: StackConfig) -> dict[str, dict[str, str]]:
    if not config.pid_file.is_file():
        return {}
    try:
        data = json.loads(config.pid_file.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    records: dict[str, dict[str, str]] = {}
    for key, value in data.items():
        name = str(key)
        if isinstance(value, int):
            records[name] = {"pid": str(value)}
        elif isinstance(value, dict) and "pid" in value:
            records[name] = {str(k): str(v) for k, v in value.items()}
    return records


def _read_pids(config: StackConfig) -> dict[str, int]:
    records = _read_records(config)
    found: dict[str, int] = {}
    for name, record in records.items():
        try:
            found[name] = int(record["pid"])
        except (KeyError, ValueError):
            continue
    return found


def _write_pids(config: StackConfig, pids: dict[str, int]) -> None:
    """Write process records. Callers that start a process should use ``_record_started``."""

    config.state_dir.mkdir(parents=True, exist_ok=True)
    existing = _read_records(config)
    payload: dict[str, object] = {}
    for name, pid in pids.items():
        previous = existing.get(name)
        if previous and previous.get("pid") == str(pid) and previous.get("created"):
            payload[name] = previous
        else:
            payload[name] = {"pid": str(pid)}
    config.pid_file.write_text(json.dumps(payload), encoding="utf-8")


def _record_started(config: StackConfig, name: str, pid: int) -> None:
    identity = None
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        identity = observe_process(pid)
        if identity is not None and identity["created"]:
            break
        time.sleep(0.1)
    if identity is None or not identity["created"]:
        raise StackError(f"could not record the identity of the {name} process")
    records = _read_records(config)
    records[name] = identity
    config.state_dir.mkdir(parents=True, exist_ok=True)
    config.pid_file.write_text(json.dumps(records), encoding="utf-8")


class _StackLock:
    def __init__(self, config: StackConfig) -> None:
        self.config = config
        self.handle: Any = None

    def __enter__(self) -> _StackLock:
        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        self.handle = self.config.lock_file.open("a+b")
        if sys.platform == "win32":
            try:
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                self.handle.close()
                self.handle = None
                raise StackError(
                    "another launcher operation holds the stack lock"
                ) from error
        return self

    def __exit__(self, *exc: object) -> None:
        if self.handle is None:
            return
        if sys.platform == "win32":
            try:
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        self.handle.close()
        self.handle = None


def start_awre(config: StackConfig) -> subprocess.Popen[bytes]:
    validate_ports(config)
    require_free_port(config.awre_port, "AWRE")
    assert config.awre_database is not None
    config.awre_database.parent.mkdir(parents=True, exist_ok=True)
    process = _spawn(
        [
            sys.executable,
            "-m",
            "awre.api",
            "--host",
            LOOPBACK,
            "--port",
            str(config.awre_port),
        ],
        awre_environment(config),
        config.state_dir / "logs" / "awre.log",
        REPO_ROOT,
    )
    _record_started(config, "awre", process.pid)
    try:
        wait_until(lambda: _http_ok(f"{config.awre_url}/health"), "AWRE", 40)
        wait_until(
            lambda: _http_ok(f"{config.awre_url}/dashboard"), "the dashboard", 20
        )
        require_loopback_listener(config.awre_port, "AWRE")
    except StackError:
        stop_awre(config)
        raise
    return process


def _stop_recorded(config: StackConfig, name: str) -> None:
    records = _read_records(config)
    record = records.get(name)
    if record is None:
        return
    try:
        pid = int(record["pid"])
    except (KeyError, ValueError) as error:
        raise StackError(
            f"the recorded {name} process identity is invalid; nothing was stopped"
        ) from error
    observed = observe_process(pid)
    if observed is not None and not _identity_matches(name, record, observed):
        raise StackError(
            f"recorded {name} pid {pid} does not match the process this launcher started; "
            "the unrelated process was not stopped"
        )
    records.pop(name, None)
    config.pid_file.write_text(json.dumps(records), encoding="utf-8")
    if observed is None:
        return
    _kill_tree(pid)


def stop_awre(config: StackConfig) -> None:
    _stop_recorded(config, "awre")
    deadline = time.monotonic() + 10
    while port_in_use(config.awre_port) and time.monotonic() < deadline:
        time.sleep(0.2)


def start_n8n(
    config: StackConfig, *, import_first: bool = True, workflow: Path = WORKFLOW_FILE
) -> subprocess.Popen[bytes]:
    validate_ports(config)
    require_free_port(config.n8n_port, "n8n")
    require_free_port(config.broker_port, "n8n task broker")
    if import_first:
        prepare_workflow(config, workflow)
    process = _spawn(
        [str(config.node_exe), str(config.n8n_bin), "start"],
        n8n_environment(config),
        config.state_dir / "logs" / "n8n.log",
        config.n8n_data_dir,
    )
    _record_started(config, "n8n", process.pid)
    try:
        wait_until(lambda: _http_ok(f"{config.n8n_url}/healthz"), "n8n", 120)
        wait_until(lambda: _webhook_registered(config), "the n8n webhook", 60)
        require_loopback_listener(config.n8n_port, "n8n")
        if import_first:
            confirm_workflow_marker(config)
    except StackError:
        stop_n8n(config)
        raise
    return process


def _webhook_registered(config: StackConfig) -> bool:
    """A GET on a POST-only production webhook is answered 404 with a hint when the webhook is NOT
    registered, and 404 "not registered for GET" when it is. Both are 404, so look at the message."""

    try:
        request = urllib.request.Request(config.webhook_url, method="GET")
        urllib.request.urlopen(request, timeout=3)  # noqa: S310 - loopback
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        return "not registered for GET" in body or "POST" in body
    except (urllib.error.URLError, OSError):
        return False
    return True


def stop_n8n(config: StackConfig) -> None:
    _stop_recorded(config, "n8n")
    deadline = time.monotonic() + 15
    while port_in_use(config.n8n_port) and time.monotonic() < deadline:
        time.sleep(0.2)


def stop_all(config: StackConfig) -> None:
    stop_n8n(config)
    stop_awre(config)


def recorded_healthy(config: StackConfig, name: str) -> bool:
    """True only when this launcher recorded the process and it still matches and responds."""

    record = _read_records(config).get(name)
    if record is None:
        return False
    try:
        pid = int(record["pid"])
    except (KeyError, ValueError):
        return False
    observed = observe_process(pid)
    if observed is None or not _identity_matches(name, record, observed):
        return False
    if name == "awre":
        return _http_ok(f"{config.awre_url}/health") and _http_ok(
            f"{config.awre_url}/dashboard"
        )
    if name == "n8n":
        return _http_ok(f"{config.n8n_url}/healthz") and _webhook_registered(config)
    return False


def ensure_awre(config: StackConfig) -> bool:
    """Start AWRE unless this launcher's recorded process is already healthy.

    Returns True when the recorded process was already running.
    """

    if recorded_healthy(config, "awre"):
        require_loopback_listener(config.awre_port, "AWRE")
        return True
    start_awre(config)
    return False


def ensure_n8n(config: StackConfig) -> bool:
    """Start n8n unless this launcher's recorded process is already healthy."""

    if recorded_healthy(config, "n8n"):
        require_loopback_listener(config.n8n_port, "n8n")
        return True
    start_n8n(config)
    return False


def start_services(config: StackConfig, *, awre_only: bool = False) -> dict[str, bool]:
    """Start the requested services. A repeated start of a healthy recorded stack is a no-op."""

    validate_ports(config)
    started_awre_now = not ensure_awre(config)
    n8n_already = False
    if not awre_only:
        try:
            n8n_already = ensure_n8n(config)
        except StackError:
            if started_awre_now:
                stop_awre(config)
            raise
    return {
        "awre_already_running": not started_awre_now,
        "n8n_already_running": n8n_already,
        "awre_only": awre_only,
    }


def status(config: StackConfig) -> dict[str, Any]:
    pids = _read_pids(config)
    return {
        "awre": {
            "url": config.awre_url,
            "dashboard": f"{config.awre_url}/dashboard",
            "recorded_pid": pids.get("awre"),
            "responding": _http_ok(f"{config.awre_url}/health"),
            "dashboard_responding": _http_ok(f"{config.awre_url}/dashboard"),
        },
        "n8n": {
            "url": config.n8n_url,
            "webhook": config.webhook_url,
            "recorded_pid": pids.get("n8n"),
            "responding": _http_ok(f"{config.n8n_url}/healthz"),
        },
    }


# ----------------------------------------------------------------------------------- CLI


def _config_from(args: argparse.Namespace) -> StackConfig:
    return StackConfig(
        awre_port=args.awre_port,
        n8n_port=args.n8n_port,
        awre_database=Path(args.database) if args.database else None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Isolated local AWRE + n8n stack (loopback only)."
    )
    parser.add_argument("command", choices=["start", "stop", "status"])
    parser.add_argument("--awre-port", type=int, default=DEFAULT_AWRE_PORT)
    parser.add_argument("--n8n-port", type=int, default=DEFAULT_N8N_PORT)
    parser.add_argument(
        "--database", help="AWRE SQLite file (default: runtime/n8n/stack/awre-stack.db)"
    )
    parser.add_argument(
        "--awre-only",
        action="store_true",
        help="start AWRE and the dashboard without requiring or starting n8n",
    )
    parser.add_argument(
        "--state-root",
        help="isolated launcher state directory (default: runtime/n8n/stack)",
    )
    args = parser.parse_args(argv)
    config = _config_from(args)
    if args.state_root:
        config = StackConfig(
            awre_port=args.awre_port,
            n8n_port=args.n8n_port,
            awre_database=Path(args.database) if args.database else None,
            state_root=Path(args.state_root),
        )
    try:
        if args.command == "start":
            validate_ports(config)
            if args.awre_only:
                check_api_prerequisites()
                print("AWRE and dashboard start without n8n. n8n is optional.")
            else:
                versions = check_prerequisites(config)
                print(
                    f"Node.js {versions['node']}, npm {versions['npm']}, n8n {versions['n8n']} (isolated under runtime/n8n)"
                )
            with _StackLock(config):
                outcome = start_services(config, awre_only=args.awre_only)
            if outcome["awre_already_running"]:
                print(
                    f"AWRE already running (offline, SIMULATED extraction): {config.awre_url}/docs"
                )
            else:
                print(
                    f"AWRE ready (offline, SIMULATED extraction): {config.awre_url}/docs"
                )
            print(f"Dashboard: {config.awre_url}/dashboard")
            if args.awre_only:
                print(
                    "n8n was not started. Dashboard submissions call FastAPI directly."
                )
            elif outcome["n8n_already_running"]:
                print(
                    f"n8n already running: editor {config.n8n_url}  |  webhook (POST) {config.webhook_url}"
                )
            else:
                print(
                    f"n8n ready: editor {config.n8n_url}  |  webhook (POST) {config.webhook_url}"
                )
            print(
                "Services are bound to 127.0.0.1 only. Stop them with: python integrations/n8n/stack.py stop"
            )
        elif args.command == "stop":
            with _StackLock(config):
                stop_all(config)
            print(
                "Stopped the AWRE and n8n processes recorded by this launcher (if any were running)."
            )
        else:
            print(json.dumps(status(config), indent=2))
    except StackError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
