"""Isolated local stack for the AWRE + n8n integration (Day 003 Task 003).

Starts and stops, on this machine only:

* AWRE (``python -m awre.api``) in offline, simulated mode, bound to 127.0.0.1
* the pinned n8n installed by ``scripts/install_local_n8n.ps1``, bound to 127.0.0.1

Both child processes receive a *minimal, explicit* environment. Nothing from the parent
environment is passed on except what is listed here, so no ``GEMINI_*`` or other credential can
reach either process, and ``USERPROFILE`` / ``HOME`` are redirected into the runtime directory so n8n
can never touch a personal ``~/.n8n`` instance.

Only processes recorded in ``<runtime>/stack/pids.json`` are ever stopped. An occupied port is an
explicit error; nothing else is terminated.

Usage (normally through ``scripts/start_local_stack.ps1``)::

    python integrations/n8n/stack.py start [--awre-port 8000] [--n8n-port 5678]
    python integrations/n8n/stack.py status
    python integrations/n8n/stack.py stop
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_FILE = REPO_ROOT / "integrations" / "n8n" / "workflows" / "awre-document-processing.json"
WEBHOOK_PATH = "/webhook/awre-submit"
LOOPBACK = "127.0.0.1"
DEFAULT_AWRE_PORT = 8000
DEFAULT_N8N_PORT = 5678

#: n8n request bounds (MiB). They bound what n8n buffers; AWRE's own byte limits remain the
#: authoritative ones and are smaller (1 MiB per file by default).
N8N_PAYLOAD_SIZE_MAX_MIB = 4
N8N_FORMDATA_FILE_SIZE_MAX_MIB = 4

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
        self.state_dir = self.state_root if self.state_root is not None else self.runtime_dir / "stack"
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


# --------------------------------------------------------------------------- prerequisites


def installed_versions(config: StackConfig) -> dict[str, str]:
    path = config.runtime_dir / "versions.json"
    if not path.is_file():
        raise StackError(
            "n8n is not installed. Run: powershell -ExecutionPolicy Bypass -File scripts\\install_local_n8n.ps1"
        )
    versions: dict[str, str] = json.loads(path.read_text(encoding="utf-8-sig"))
    return versions


def check_prerequisites(config: StackConfig) -> dict[str, str]:
    versions = installed_versions(config)
    for path in (config.node_exe, config.n8n_bin):
        if not path.is_file():
            raise StackError(f"missing {path.relative_to(REPO_ROOT)}; run scripts\\install_local_n8n.ps1")
    if not WORKFLOW_FILE.is_file():
        raise StackError(f"missing {WORKFLOW_FILE.relative_to(REPO_ROOT)}")
    probe = subprocess.run(
        [sys.executable, "-c", "import fastapi, uvicorn, multipart"],
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        raise StackError('the API dependencies are missing; run: pip install -e ".[api,dev]"')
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


# ------------------------------------------------------------------------- environments


def _system_environment() -> dict[str, str]:
    """The few Windows variables a child process needs. Nothing else is inherited."""

    keep = ("SystemRoot", "SYSTEMROOT", "windir", "ComSpec", "PATHEXT", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS")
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


def _spawn(command: list[str], env: dict[str, str], log: Path, cwd: Path) -> subprocess.Popen[bytes]:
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
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
        )
    finally:
        handle.close()  # the child keeps its own duplicate of the handle


def _kill_tree(pid: int) -> None:
    """Stop one process we started and its children. Never called for any other pid."""

    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
    else:  # pragma: no cover - the project targets Windows for this integration
        try:
            os.kill(pid, 15)
        except OSError:
            pass


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, check=False)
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


def run_n8n_cli(config: StackConfig, args: list[str], timeout: float = 180) -> subprocess.CompletedProcess[str]:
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
        raise StackError("n8n list:workflow failed: " + (result.stderr or result.stdout).strip()[-600:])
    rows = []
    for line in result.stdout.splitlines():
        if "|" in line and not line.startswith("["):
            identifier, _, name = line.partition("|")
            rows.append((identifier.strip(), name.strip()))
    return rows


def import_workflow(config: StackConfig, workflow: Path = WORKFLOW_FILE) -> str:
    """Import the workflow, then publish (activate) it. Runs while n8n is stopped.

    ``import:workflow --activeState=fromJson`` is only supported by n8n in queue or multi-main mode;
    in the regular single-process mode used here the supported route is ``import:workflow`` followed
    by ``publish:workflow --id``. Returns the identifier n8n assigned.
    """

    name = json.loads(workflow.read_text(encoding="utf-8"))["name"]
    result = run_n8n_cli(config, ["import:workflow", f"--input={workflow}"])
    if result.returncode != 0:
        raise StackError("n8n import:workflow failed: " + (result.stderr or result.stdout).strip()[-600:])
    matches = [identifier for identifier, title in list_workflows(config) if title == name]
    if len(matches) != 1:
        raise StackError(f"expected exactly one imported workflow named {name!r}, found {len(matches)}")
    published = run_n8n_cli(config, ["publish:workflow", f"--id={matches[0]}"])
    if published.returncode != 0:
        raise StackError("n8n publish:workflow failed: " + (published.stderr or published.stdout).strip()[-600:])
    return matches[0]


def prepare_workflow(config: StackConfig, workflow: Path = WORKFLOW_FILE) -> str:
    """Make the isolated n8n hold exactly this workflow file, published.

    Observed with n8n 2.50.16: re-importing a workflow whose id already exists updates the draft but
    ``publish:workflow`` keeps serving the previously published version. So when the file content
    differs from what was imported before, the isolated user folder (which only ever contains this
    workflow) is recreated first. The folder is checked to lie inside the runtime directory.
    """

    import hashlib
    import shutil

    digest = hashlib.sha256(workflow.read_bytes()).hexdigest()
    marker = config.state_dir / "imported-workflow.sha256"
    previous = marker.read_text(encoding="utf-8").strip() if marker.is_file() else None
    if previous != digest:
        data_dir = config.n8n_data_dir.resolve()
        if config.runtime_dir.resolve() not in data_dir.parents:
            raise StackError("refusing to recreate an n8n data folder outside the runtime directory")
        if data_dir.exists():
            shutil.rmtree(data_dir)
        identifier = import_workflow(config, workflow)
        marker.write_text(digest, encoding="utf-8")
        return identifier
    matches = [identifier for identifier, _ in list_workflows(config)]
    return matches[0] if matches else import_workflow(config, workflow)


# --------------------------------------------------------------------------- start / stop


def recorded_pid(config: StackConfig, name: str) -> int | None:
    return _read_pids(config).get(name)


def listening_addresses(pid: int) -> list[str]:
    """Local ``address:port`` pairs that process ``pid`` is listening on (TCP, from ``netstat``)."""

    result = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, check=False)
    found = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "TCP" and parts[3] == "LISTENING" and parts[4] == str(pid):
            found.append(parts[1])
    return sorted(found)


def listening_on_port(port: int) -> list[str]:
    """Every local address that is listening on ``port``, whichever process owns it."""

    result = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, check=False)
    found = []
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "TCP" and parts[3] == "LISTENING" and parts[1].rsplit(":", 1)[-1] == str(port):
            found.append(parts[1])
    return sorted(found)


def _read_pids(config: StackConfig) -> dict[str, int]:
    if not config.pid_file.is_file():
        return {}
    try:
        data = json.loads(config.pid_file.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data.items()}
    except (ValueError, OSError):
        return {}


def _write_pids(config: StackConfig, pids: dict[str, int]) -> None:
    config.state_dir.mkdir(parents=True, exist_ok=True)
    config.pid_file.write_text(json.dumps(pids), encoding="utf-8")


def start_awre(config: StackConfig) -> subprocess.Popen[bytes]:
    require_free_port(config.awre_port, "AWRE")
    assert config.awre_database is not None
    config.awre_database.parent.mkdir(parents=True, exist_ok=True)
    process = _spawn(
        [sys.executable, "-m", "awre.api", "--host", LOOPBACK, "--port", str(config.awre_port)],
        awre_environment(config),
        config.state_dir / "logs" / "awre.log",
        REPO_ROOT,
    )
    pids = _read_pids(config)
    pids["awre"] = process.pid
    _write_pids(config, pids)
    try:
        wait_until(lambda: _http_ok(f"{config.awre_url}/health"), "AWRE", 40)
    except StackError:
        stop_awre(config)
        raise
    return process


def stop_awre(config: StackConfig) -> None:
    pids = _read_pids(config)
    pid = pids.pop("awre", None)
    if pid is not None:
        _kill_tree(pid)
    _write_pids(config, pids)
    deadline = time.monotonic() + 10
    while port_in_use(config.awre_port) and time.monotonic() < deadline:
        time.sleep(0.2)


def start_n8n(config: StackConfig, *, import_first: bool = True, workflow: Path = WORKFLOW_FILE) -> subprocess.Popen[bytes]:
    require_free_port(config.n8n_port, "n8n")
    if import_first:
        prepare_workflow(config, workflow)
    process = _spawn(
        [str(config.node_exe), str(config.n8n_bin), "start"],
        n8n_environment(config),
        config.state_dir / "logs" / "n8n.log",
        config.n8n_data_dir,
    )
    pids = _read_pids(config)
    pids["n8n"] = process.pid
    _write_pids(config, pids)
    try:
        wait_until(lambda: _http_ok(f"{config.n8n_url}/healthz"), "n8n", 120)
        wait_until(lambda: _webhook_registered(config), "the n8n webhook", 60)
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
    pids = _read_pids(config)
    pid = pids.pop("n8n", None)
    if pid is not None:
        _kill_tree(pid)
    _write_pids(config, pids)
    deadline = time.monotonic() + 15
    while port_in_use(config.n8n_port) and time.monotonic() < deadline:
        time.sleep(0.2)


def stop_all(config: StackConfig) -> None:
    stop_n8n(config)
    stop_awre(config)


def status(config: StackConfig) -> dict[str, Any]:
    pids = _read_pids(config)
    return {
        "awre": {"url": config.awre_url, "recorded_pid": pids.get("awre"), "responding": _http_ok(f"{config.awre_url}/health")},
        "n8n": {"url": config.n8n_url, "recorded_pid": pids.get("n8n"), "responding": _http_ok(f"{config.n8n_url}/healthz")},
    }


# ----------------------------------------------------------------------------------- CLI


def _config_from(args: argparse.Namespace) -> StackConfig:
    return StackConfig(
        awre_port=args.awre_port,
        n8n_port=args.n8n_port,
        awre_database=Path(args.database) if args.database else None,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Isolated local AWRE + n8n stack (loopback only).")
    parser.add_argument("command", choices=["start", "stop", "status"])
    parser.add_argument("--awre-port", type=int, default=DEFAULT_AWRE_PORT)
    parser.add_argument("--n8n-port", type=int, default=DEFAULT_N8N_PORT)
    parser.add_argument("--database", help="AWRE SQLite file (default: runtime/n8n/stack/awre-stack.db)")
    args = parser.parse_args(argv)
    config = _config_from(args)
    try:
        if args.command == "start":
            versions = check_prerequisites(config)
            print(f"Node.js {versions['node']}, npm {versions['npm']}, n8n {versions['n8n']} (isolated under runtime/n8n)")
            start_awre(config)
            print(f"AWRE ready (offline, SIMULATED extraction): {config.awre_url}/docs")
            try:
                start_n8n(config)
            except StackError:
                stop_awre(config)
                raise
            print(f"n8n ready: editor {config.n8n_url}  |  webhook (POST) {config.webhook_url}")
            print("Both services are bound to 127.0.0.1 only. Stop them with: python integrations/n8n/stack.py stop")
        elif args.command == "stop":
            stop_all(config)
            print("Stopped the AWRE and n8n processes recorded by this launcher (if any were running).")
        else:
            print(json.dumps(status(config), indent=2))
    except StackError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
