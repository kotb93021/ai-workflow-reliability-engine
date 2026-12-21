"""Offline safety tests for the live end-to-end harness (LIVE-001 to LIVE-005).

These tests never call Gemini and never start n8n.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from awre.extraction.errors import ConfigurationError
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.budget import (
    BudgetedExtractionProvider,
    GenerationBudgetExceeded,
)
from awre.schemas.document import DocumentKind

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "live_end_to_end_demo.py"


def _load_harness():
    spec = importlib.util.spec_from_file_location("live_end_to_end_demo", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeProvider:
    name = "fake"
    mode = "live"
    model = "fake-model"

    def __init__(self) -> None:
        self.calls = 0

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        return ProviderResponse(
            raw_text="{}",
            provider_name=self.name,
            model=self.model,
            mode=self.mode,
        )


def _request() -> ProviderRequest:
    return ProviderRequest(
        kind=DocumentKind.INVOICE,
        document_text="synthetic",
        prompt_version="test",
        system_instruction="test",
        user_prompt="test",
        response_schema={},
        max_output_tokens=16,
    )


def test_live_001_harness_refuses_without_live_flag() -> None:
    harness = _load_harness()
    with pytest.raises(harness.HarnessError, match="pass --live"):
        harness.require_live_opt_in(False)
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2
    assert "pass --live" in completed.stderr
    assert "AIza" not in completed.stdout
    assert "AIza" not in completed.stderr


def test_live_002_generation_budget_refuses_a_fifth_attempt(tmp_path: Path) -> None:
    inner = _FakeProvider()
    counter = tmp_path / "attempts.txt"
    provider = BudgetedExtractionProvider(inner, budget=4, counter_path=counter)
    for _ in range(4):
        provider.generate(_request())
    with pytest.raises(GenerationBudgetExceeded, match="budget exhausted"):
        provider.generate(_request())
    assert inner.calls == 4
    assert provider.attempts == 4
    assert counter.read_text(encoding="utf-8") == "4"


def test_live_002_invalid_budget_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="positive integer"):
        BudgetedExtractionProvider(
            _FakeProvider(), budget=0, counter_path=tmp_path / "attempts.txt"
        )


def test_live_003_missing_configuration_stops_before_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = _load_harness()
    empty = tmp_path / "empty.env"
    empty.write_text(
        "GEMINI_API_KEY=\nGEMINI_MODEL=\nAWRE_ENABLE_LIVE_LLM=false\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AWRE_ENV_FILE", str(empty))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    with pytest.raises(harness.HarnessError, match="incomplete"):
        harness.require_live_configuration()


def test_live_001_harness_module_has_no_mock_provider() -> None:
    harness = _load_harness()
    assert not hasattr(harness, "OfflineDemoProvider")
    assert not hasattr(harness, "MockExtractionProvider")
    assert harness.LIVE_MODEL == "gemini-3.8-flash"


def test_live_004_evidence_sanitization_removes_secrets_and_paths() -> None:
    harness = _load_harness()
    cleaned = harness.sanitize_evidence(
        {
            "api_key": "should-not-appear",
            "raw_text": "provider body",
            "note": "AIzaSyExampleKeyValue",
            "windows_path": r"C:\Users\omar\secret",
            "outcome": "READY_FOR_HUMAN_REVIEW",
        }
    )
    dumped = json.dumps(cleaned)
    assert "api_key" not in cleaned
    assert "raw_text" not in cleaned
    assert "AIza" not in dumped
    assert "C:\\Users" not in dumped
    assert cleaned["outcome"] == "READY_FOR_HUMAN_REVIEW"


def test_live_005_cleanup_after_failure_does_not_touch_owner_state(
    tmp_path: Path,
) -> None:
    harness = _load_harness()
    owner = tmp_path / "owner-stack"
    owner.mkdir()
    marker = owner / "keep.txt"
    marker.write_text("owner", encoding="utf-8")
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    (isolated / "temp.db").write_text("temp", encoding="utf-8")
    with pytest.raises(harness.HarnessError, match="outside the isolated runtime"):
        harness.cleanup_isolated_root(isolated)
    harness.cleanup_isolated_root(harness.ISOLATED_ROOT)
    assert marker.read_text(encoding="utf-8") == "owner"
    with pytest.raises(harness.HarnessError, match="owner runtime state"):
        harness.cleanup_isolated_root(harness.OWNER_STATE)


def test_live_005_cleanup_removes_isolated_artifacts_only(tmp_path: Path) -> None:
    harness = _load_harness()
    owner_marker = harness.OWNER_STATE
    isolated = harness.ISOLATED_ROOT
    isolated.mkdir(parents=True, exist_ok=True)
    artifact = isolated / "awre-live.db"
    artifact.write_text("temp", encoding="utf-8")
    owner_existed = owner_marker.exists()
    harness.cleanup_isolated_root(isolated)
    assert not isolated.exists()
    assert owner_marker.exists() is owner_existed
    leftover = tmp_path / "unrelated.txt"
    leftover.write_text("keep", encoding="utf-8")
    assert leftover.read_text(encoding="utf-8") == "keep"


def test_live_010_ci_and_pytest_do_not_run_the_live_harness() -> None:
    ci = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    runtime = (REPO_ROOT / ".github" / "workflows" / "n8n-runtime.yml").read_text(
        encoding="utf-8"
    )
    pytest_ini = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "live_end_to_end_demo.py" not in ci
    assert "live_end_to_end_demo.py" not in runtime
    assert "--live" not in ci
    assert "not n8n_runtime" in pytest_ini


def test_live_006_independent_expectations_exist() -> None:
    harness = _load_harness()
    expectations = harness.load_expectations()
    assert expectations["experiment_a"]["fields"]["total_amount"] == "1250.00"
    assert expectations["experiment_b"]["fields"]["total_amount"] == "1400.00"
    assert (
        expectations["experiment_b"]["when_extraction_and_verification_succeed"][
            "rule_004_discrepancy"
        ]
        == "150.00"
    )
    assert (
        harness.file_sha256(harness.CONTRACT)
        == expectations["contract"]["content_sha256"]
    )
    assert (
        harness.file_sha256(harness.MATCHING)
        == expectations["experiment_a"]["content_sha256"]
    )
    assert (
        harness.file_sha256(harness.OVERBILLED)
        == expectations["experiment_b"]["content_sha256"]
    )
