"""Static checks of the exported n8n workflow and of the isolated-stack launcher (REQ-050 to REQ-059).

CLASS: static inspection. Reading the exported JSON is NOT runtime verification: nothing here proves
that n8n executes the workflow correctly. That is what the ``n8n_runtime`` suite is for
(``pytest -m n8n_runtime``). Expected graph and limits are written out literally below; they are not
derived from the workflow under test.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from tests.n8n_support import REPO_ROOT, WORKFLOW_FILE, stack

SOURCE = WORKFLOW_FILE.read_text(encoding="utf-8")
WORKFLOW: dict[str, Any] = json.loads(SOURCE)
NODES = {node["name"]: node for node in WORKFLOW["nodes"]}

ROUTE_OUTPUTS = [
    ("READY_FOR_HUMAN_REVIEW", "Human Review Required"),
    ("SOURCE_VERIFICATION_REQUIRED", "Source Verification Required"),
    ("BUSINESS_EXCEPTION", "Business Exception Review"),
    ("DUPLICATE_BLOCKED", "Stop Duplicate Processing"),
    ("DUPLICATE_CONFLICT", "Duplicate Conflict Review"),
    ("IDEMPOTENT_REPLAY", "Reference Original Result"),
    ("IDEMPOTENCY_CONFLICT", "Request Conflict"),
    ("RETRYABLE_FAILURE", "Safe Retry Instruction"),
    ("PROCESSING_FAILED", "Operator Intervention"),
    ("REQUEST_REJECTED", "Request Rejected By AWRE"),
    ("INVALID_BACKEND_RESPONSE", "Failed Closed"),
]


def targets(source: str, lane: int = 0) -> list[str]:
    lanes = WORKFLOW["connections"].get(source, {}).get("main", [])
    return [] if lane >= len(lanes) else [edge["node"] for edge in lanes[lane]]


# ------------------------------------------------------------------------------- N8N-001


def test_n8n_001_the_export_is_valid_json_with_the_expected_shape() -> None:
    assert SOURCE.endswith("\n")
    assert set(WORKFLOW) == {
        "id",
        "name",
        "active",
        "nodes",
        "connections",
        "settings",
        "pinData",
    }
    assert WORKFLOW["name"] == "AWRE Document Processing"
    assert (
        WORKFLOW["active"] is False
    )  # activation is the explicit publish step documented in the README
    assert WORKFLOW["pinData"] == {}
    assert len(WORKFLOW["nodes"]) == 21 and len(NODES) == 21  # unique node names
    assert len({node["id"] for node in WORKFLOW["nodes"]}) == 21
    for node in WORKFLOW["nodes"]:
        assert isinstance(node["position"], list) and len(node["position"]) == 2
        assert isinstance(node["typeVersion"], (int, float))
        assert node["type"].startswith(
            "n8n-nodes-base."
        )  # core nodes only, no community package
    settings = WORKFLOW["settings"]
    assert settings["executionOrder"] == "v1"
    assert settings["executionTimeout"] == 90  # a bounded execution


# ------------------------------------------------------------------------------- N8N-002


def test_n8n_002_the_connections_form_the_documented_graph() -> None:
    assert targets("Webhook") == ["Validate Incoming Request"]
    assert targets("Validate Incoming Request") == ["Request Valid?"]
    assert targets("Request Valid?", 0) == ["Forward Documents to AWRE"]
    assert targets("Request Valid?", 1) == ["Request Rejected At Gateway"]
    assert targets("Forward Documents to AWRE") == ["Normalize AWRE Response"]
    assert targets("Normalize AWRE Response") == ["Route by AWRE Outcome"]
    for lane, (route, branch) in enumerate(ROUTE_OUTPUTS):
        assert targets("Route by AWRE Outcome", lane) == [branch], route
    assert targets("Route by AWRE Outcome", len(ROUTE_OUTPUTS)) == [
        "Unrecognized Route Failed Closed"
    ]
    for branch in [name for _, name in ROUTE_OUTPUTS] + [
        "Unrecognized Route Failed Closed",
        "Request Rejected At Gateway",
    ]:
        assert targets(branch) == ["Build Automation Response"], branch
    assert targets("Build Automation Response") == ["Respond to Webhook"]
    assert targets("Respond to Webhook") == []
    # Nothing else is connected: every connection source is one of the nodes listed above.
    assert (
        len(WORKFLOW["connections"])
        == 1 + 1 + 1 + 1 + 1 + 1 + len(ROUTE_OUTPUTS) + 2 + 1
    )


def test_n8n_002_the_switch_names_every_awre_outcome_and_has_a_fail_closed_fallback() -> (
    None
):
    switch = NODES["Route by AWRE Outcome"]["parameters"]
    rules = switch["rules"]["values"]
    assert [rule["outputKey"] for rule in rules] == [
        route for route, _ in ROUTE_OUTPUTS
    ]
    for rule, (route, _) in zip(rules, ROUTE_OUTPUTS, strict=True):
        condition = rule["conditions"]["conditions"][0]
        assert condition["leftValue"] == "={{ $json.route }}"
        assert condition["rightValue"] == route
        assert condition["operator"] == {"type": "string", "operation": "equals"}
        assert (
            rule["conditions"]["options"]["typeValidation"] == "strict"
        )  # no loose coercion
    assert (
        switch["options"]["fallbackOutput"] == "extra"
    )  # an unknown route is never a success


def test_n8n_002_business_exception_and_source_verification_never_share_the_normal_branch() -> (
    None
):
    owners = {
        route: [
            name
            for name in NODES
            if NODES[name]["type"] == "n8n-nodes-base.set" and name == branch
        ]
        for route, branch in ROUTE_OUTPUTS
    }
    assert all(len(names) == 1 for names in owners.values())
    assigned = {}
    for _, branch in ROUTE_OUTPUTS:
        values = {
            a["name"]: a["value"]
            for a in NODES[branch]["parameters"]["assignments"]["assignments"]
        }
        assigned[branch] = values["automation_status"]
    assert len(set(assigned.values())) == len(
        ROUTE_OUTPUTS
    )  # eleven branches, eleven distinct statuses
    for branch in ("Business Exception Review", "Source Verification Required"):
        assert assigned[branch] != assigned["Human Review Required"]


def test_n8n_002_only_three_small_code_nodes_exist_and_everything_else_is_native() -> (
    None
):
    code_nodes = sorted(
        name for name, node in NODES.items() if node["type"] == "n8n-nodes-base.code"
    )
    assert code_nodes == [
        "Build Automation Response",
        "Normalize AWRE Response",
        "Validate Incoming Request",
    ]
    for name in code_nodes:
        source = NODES[name]["parameters"]["jsCode"]
        assert len(source.splitlines()) < 120, name  # small by design
        for forbidden in (
            "require(",
            "import ",
            "fetch(",
            "http:",
            "https:",
            "$env",
            "process.",
            "eval(",
            "Function(",
        ):
            assert forbidden not in source, (name, forbidden)
    kinds = sorted({node["type"].split(".")[-1] for node in WORKFLOW["nodes"]})
    assert kinds == [
        "code",
        "httpRequest",
        "if",
        "respondToWebhook",
        "set",
        "switch",
        "webhook",
    ]


def test_n8n_002_the_code_nodes_implement_no_awre_domain_logic() -> None:
    combined = "\n".join(
        NODES[n]["parameters"]["jsCode"]
        for n in NODES
        if "jsCode" in NODES[n]["parameters"]
    )
    for term in (
        "total_amount",
        "invoice_id",
        "vendor",
        "Decimal",
        "parseFloat",
        "tolerance",
        "fingerprint",
        "sha256(",
        "digest",
        "createHash",
    ):
        assert term not in combined, term


# ------------------------------------------------------------------------------- N8N-003


def walk(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, inner in value.items():
            found.append(str(key))
            found.extend(walk(inner))
    elif isinstance(value, list):
        for inner in value:
            found.extend(walk(inner))
    elif isinstance(value, str):
        found.append(value)
    return found


def test_n8n_003_the_export_holds_no_credentials_accounts_execution_data_or_private_paths() -> (
    None
):
    for node in WORKFLOW["nodes"]:
        assert "credentials" not in node
        assert set(node) <= set(
            (
                "id",
                "name",
                "type",
                "typeVersion",
                "position",
                "parameters",
                "webhookId",
                "onError",
                "retryOnFail",
            )
        )
    for banned_key in (
        "shared",
        "createdAt",
        "updatedAt",
        "versionId",
        "activeVersionId",
        "creatorId",
        "project",
        "projectId",
        "tags",
        "staticData",
        "meta",
    ):
        assert banned_key not in WORKFLOW
    keys_and_strings = walk(WORKFLOW)
    assert "credentials" not in keys_and_strings
    lowered = SOURCE.lower()
    for fragment in (
        "c:\\\\",
        "c:/users",
        "appdata",
        "\\\\users\\\\",
        "/home/",
        "aiza",
        "gemini_",
        "google_api",
        "api_key",
        "apikey",
        "password",
        "bearer ",
        "secret",
        "$env",
        "authorization",
        "begin private key",
    ):
        assert fragment not in lowered, fragment
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", SOURCE), (
        "no e-mail address may be exported"
    )
    assert not re.search(
        r"\b\d{1,3}(\.\d{1,3}){3}\b", SOURCE.replace("127.0.0.1", "")
    ), "no address other than loopback"


# ----------------------------------------------------------------------------- N8N-027 (S)


def test_n8n_027_the_only_outbound_call_has_a_fixed_trusted_url_and_bounded_behavior() -> (
    None
):
    requests = [
        node
        for node in WORKFLOW["nodes"]
        if node["type"] == "n8n-nodes-base.httpRequest"
    ]
    assert [node["name"] for node in requests] == ["Forward Documents to AWRE"]
    node = requests[0]
    parameters = node["parameters"]
    assert (
        parameters["url"] == "http://127.0.0.1:8000/api/v1/workflows"
    )  # a literal, not an expression
    assert not parameters["url"].startswith("=")
    assert parameters["method"] == "POST"
    assert "authentication" not in parameters and "credentials" not in node
    assert parameters["options"]["timeout"] == 30000
    assert parameters["options"]["redirect"] == {"redirect": {"followRedirects": False}}
    assert node["retryOnFail"] is False  # no automatic submission retry
    assert (
        node["onError"] == "continueRegularOutput"
    )  # a transport failure is routed, never thrown
    headers = parameters["headerParameters"]["parameters"]
    assert headers == [
        {"name": "Idempotency-Key", "value": "={{ $json.idempotencyKey }}"}
    ]
    body = parameters["bodyParameters"]["parameters"]
    assert body == [
        {
            "parameterType": "formBinaryData",
            "name": "contract",
            "inputDataFieldName": "contract",
        },
        {
            "parameterType": "formBinaryData",
            "name": "invoice",
            "inputDataFieldName": "invoice",
        },
    ]
    assert parameters["contentType"] == "multipart-form-data"


def test_n8n_027_no_node_can_run_commands_touch_files_or_reach_other_services() -> None:
    forbidden = {
        "executeCommand",
        "ssh",
        "readWriteFile",
        "readBinaryFiles",
        "writeBinaryFile",
        "localFileTrigger",
        "emailSend",
        "slack",
        "telegram",
        "gmail",
        "microsoftOutlook",
        "stripe",
        "paypal",
        "executeWorkflow",
        "webhookTrigger",
        "form",
        "formTrigger",
        "n8nTrigger",
        "n8n",
        "mcpClientTool",
    }
    for node in WORKFLOW["nodes"]:
        assert node["type"].split(".")[-1] not in forbidden, node["name"]
    webhook = NODES["Webhook"]["parameters"]
    assert (
        webhook["httpMethod"] == "POST"
        and webhook["path"] == "awre-submit"
        and webhook["responseMode"] == "responseNode"
    )
    assert (
        "authentication" not in webhook
    )  # documented limitation: the prototype webhook is unauthenticated
    hosts = set(re.findall(r"https?://[^\s\"'`)]+", SOURCE))
    assert hosts == {"http://127.0.0.1:8000/api/v1/workflows"}


# ------------------------------------------------------- the isolated stack launcher (static)


def test_n8n_stack_environments_are_clean_loopback_only_and_carry_no_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "sk-TEST-NOT-A-REAL-KEY")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-TEST-NOT-A-REAL-KEY-2")
    monkeypatch.setenv("AWRE_PROVIDER", "gemini")
    monkeypatch.setenv("SOME_UNRELATED_TOKEN", "unrelated-secret-value")
    config = stack.StackConfig(state_root=tmp_path / "state")
    n8n_env = stack.n8n_environment(config)
    awre_env = stack.awre_environment(config)
    for env in (n8n_env, awre_env):
        joined = json.dumps(env)
        assert "sk-TEST" not in joined and "unrelated-secret-value" not in joined
        assert not any(
            name.upper().startswith(("GEMINI", "GOOGLE", "AWRE_PROVIDER"))
            for name in env
        )
    assert awre_env["AWRE_API_MODE"] == "offline"
    assert awre_env["AWRE_ENV_FILE"].endswith("no-such.env")
    assert not Path(awre_env["AWRE_ENV_FILE"]).exists()
    assert (
        n8n_env["N8N_LISTEN_ADDRESS"] == "127.0.0.1"
        and n8n_env["N8N_HOST"] == "127.0.0.1"
    )
    for flag in (
        "N8N_DIAGNOSTICS_ENABLED",
        "N8N_VERSION_NOTIFICATIONS_ENABLED",
        "N8N_TEMPLATES_ENABLED",
        "N8N_HIRING_BANNER_ENABLED",
        "N8N_PERSONALIZATION_ENABLED",
        "N8N_AI_ENABLED",
        "N8N_COMMUNITY_PACKAGES_ENABLED",
    ):
        assert n8n_env[flag] == "false", flag
    assert n8n_env["N8N_BLOCK_ENV_ACCESS_IN_NODE"] == "true"
    for name in ("USERPROFILE", "HOME", "APPDATA", "N8N_USER_FOLDER"):
        assert str(tmp_path) in n8n_env[name], (
            name
        )  # nothing points at the real user profile
    excluded = json.loads(n8n_env["NODES_EXCLUDE"])
    assert (
        "n8n-nodes-base.executeCommand" in excluded
        and "n8n-nodes-base.readWriteFile" in excluded
    )


def test_n8n_stack_refuses_an_occupied_port_without_touching_the_process() -> None:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        port = holder.getsockname()[1]
        with pytest.raises(stack.StackError, match="already in use"):
            stack.require_free_port(port, "test")
        # The holder is still listening: nothing was killed or closed.
        assert holder.fileno() != -1


def test_n8n_workflow_fingerprint_refuses_to_recreate_a_data_folder_outside_the_runtime(
    tmp_path: Path,
) -> None:
    config = stack.StackConfig(
        runtime_dir=tmp_path / "rt", state_root=tmp_path / "elsewhere"
    )
    (config.n8n_data_dir).mkdir(parents=True)
    marker = config.n8n_data_dir / "keep-me.txt"
    marker.write_text("owner-state", encoding="utf-8")
    with pytest.raises(stack.StackError, match="outside the runtime directory"):
        stack.prepare_workflow(config, WORKFLOW_FILE)
    assert marker.read_text(encoding="utf-8") == "owner-state"


def test_n8n_runtime_directories_are_ignored_by_git() -> None:
    ignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert (
        "runtime/" in ignore
        and ".env" in ignore
        and "*.db" in ignore
        and "*.log" in ignore
    )


# ------------------------------------------------------- the sanitizer and the PowerShell scripts (static)


def _load_exporter() -> Any:
    import importlib.util

    path = REPO_ROOT / "integrations" / "n8n" / "export_workflow.py"
    spec = importlib.util.spec_from_file_location(
        "awre_n8n_export_workflow_under_test", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _raw_export() -> dict[str, Any]:
    """A raw export as n8n would write it: everything the sanitizer must drop, plus one real-looking node."""
    return {
        "id": "wf-1",
        "name": "AWRE Document Processing",
        "active": True,
        "createdAt": "2026-12-20T00:00:00.000Z",
        "updatedAt": "2026-12-20T00:00:01.000Z",
        "versionId": "v-1",
        "activeVersionId": "v-1",
        "shared": [
            {
                "role": "workflow:owner",
                "project": {"name": "Local Owner <owner@example.invalid>"},
            }
        ],
        "tags": [{"name": "private"}],
        "meta": {"instanceId": "instance-abc"},
        "staticData": {"x": 1},
        "pinData": {},
        "settings": {"executionOrder": "v1"},
        "connections": {},
        "nodes": [
            {
                "id": "n-1",
                "name": "Webhook",
                "type": "n8n-nodes-base.webhook",
                "typeVersion": 2,
                "position": [0, 0],
                "parameters": {"path": "awre-submit"},
                "webhookId": "w-1",
                "extraInternalField": "must be dropped",
            }
        ],
    }


def test_n8n_003_the_sanitizer_drops_everything_outside_its_allow_list_and_deactivates() -> (
    None
):
    exporter = _load_exporter()
    clean = exporter.sanitize_workflow(_raw_export())
    assert set(clean) == {
        "id",
        "name",
        "active",
        "nodes",
        "connections",
        "settings",
        "pinData",
    }
    assert clean["active"] is False and clean["pinData"] == {}
    assert clean["nodes"] == [
        {
            "id": "n-1",
            "name": "Webhook",
            "type": "n8n-nodes-base.webhook",
            "typeVersion": 2,
            "position": [0, 0],
            "parameters": {"path": "awre-submit"},
            "webhookId": "w-1",
        }
    ]
    serialized = json.dumps(clean)
    for leaked in (
        "owner@example",
        "instance-abc",
        "private",
        "2026-12-20T",
        "must be dropped",
    ):
        assert leaked not in serialized, leaked


def test_n8n_003_the_sanitizer_refuses_credentials_instead_of_silently_removing_them() -> (
    None
):
    exporter = _load_exporter()
    raw = _raw_export()
    raw["nodes"][0]["credentials"] = {"httpHeaderAuth": {"id": "1", "name": "my token"}}
    with pytest.raises(exporter.SanitizeError, match="credentials"):
        exporter.sanitize_workflow(raw)


def test_n8n_003_the_sanitizer_refuses_pinned_execution_data() -> None:
    exporter = _load_exporter()
    raw = _raw_export()
    raw["pinData"] = {"Webhook": [{"json": {"body": "customer data"}}]}
    with pytest.raises(exporter.SanitizeError, match="pinned"):
        exporter.sanitize_workflow(raw)


SCRIPTS = [
    REPO_ROOT / "scripts" / "start_local_stack.ps1",
    REPO_ROOT / "scripts" / "install_local_n8n.ps1",
]
FORBIDDEN_IN_SCRIPTS = [
    # (pattern, why it is forbidden)
    (r"get-content[^\r\n]*\.env\b", "reads the owner's .env"),
    (r"\bgc\b[^\r\n]*\.env\b", "reads the owner's .env"),
    (r"dotenv", "loads a .env file"),
    (r"stop-process\s+-name", "kills processes by name"),
    (r"taskkill[^\r\n]*/im", "kills processes by image name"),
    (r"get-process\s+-name", "enumerates processes by name"),
    (r"invoke-expression|\biex\b", "evaluates strings as code"),
    (r"-verb\s+runas", "requests administrator rights"),
    (r"set-executionpolicy", "changes a system security setting"),
    (r"npm(\.cmd)?['\"]?\s+(install|i)\s+(-g|--global)", "global install"),
    (
        r"--global|\bsetx\b|\breg\s+add\b|set-itemproperty\s+hk",
        "changes system or user-wide settings",
    ),
    (r"ngrok|cloudflared|localtunnel|--tunnel", "opens a public tunnel"),
    (r"0\.0\.0\.0", "binds on all interfaces"),
]


@pytest.mark.parametrize("script", SCRIPTS, ids=[path.name for path in SCRIPTS])
def test_n8n_the_powershell_scripts_contain_no_forbidden_operation(
    script: Path,
) -> None:
    text = script.read_text(encoding="utf-8").lower()
    for pattern, why in FORBIDDEN_IN_SCRIPTS:
        assert not re.search(pattern, text), f"{script.name}: {why}"


def test_n8n_the_launcher_never_kills_a_process_it_did_not_record() -> None:
    source = (REPO_ROOT / "integrations" / "n8n" / "stack.py").read_text(
        encoding="utf-8"
    )
    assert (
        "/IM" not in source and "process_iter" not in source and "pkill" not in source
    )
    assert (
        source.count("taskkill") == 1 and '"/PID"' in source
    )  # the one kill is by recorded process id
