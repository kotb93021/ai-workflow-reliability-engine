"""Unit tests for local settings loading (REQ-012, REQ-015).

Expected values are written out literally in each test. They are never derived
by calling the loader under test.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest

from awre.config import ConfigError, Settings, load_settings
from awre.extraction.factory import build_provider
from awre.extraction.providers.mock import MockExtractionProvider

REPO_ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER_KEY = "placeholder-not-a-real-secret"

OFFLINE_DOTENV = (
    "GEMINI_API_KEY=\n"
    "GEMINI_MODEL=gemini-3.8-flash\n"
    "GEMINI_TIMEOUT_SECONDS=30\n"
    "AWRE_PROVIDER=mock\n"
    "AWRE_ENABLE_LIVE_LLM=false\n"
)


def _write(tmp_path: Path, content: str | bytes) -> Path:
    path = tmp_path / ".env"
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8", newline="")
    return path


def test_settings_repr_does_not_include_secret_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", PLACEHOLDER_KEY)
    monkeypatch.setenv("OPENAI_MODEL", "example-model")
    settings = load_settings()
    rendered = repr(settings)
    assert settings.openai_api_key_present is True
    assert PLACEHOLDER_KEY not in rendered
    assert "openai_api_key=set" in rendered
    assert settings.openai_model == "example-model"


def test_blank_environment_values_are_treated_as_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "  ")
    settings = load_settings()
    assert settings.openai_api_key is None
    assert settings.openai_model is None
    assert "openai_api_key=unset" in repr(settings)


def test_gemini_key_is_redacted_and_live_mode_defaults_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", PLACEHOLDER_KEY)
    settings = load_settings()
    rendered = repr(settings)
    assert settings.gemini_api_key_present is True
    assert PLACEHOLDER_KEY not in rendered
    assert "gemini_api_key=set" in rendered
    assert settings.enable_live_llm is False
    assert settings.provider == "mock"


def test_cfg_001_documented_offline_dotenv_loads(tmp_path: Path) -> None:
    settings = load_settings(env_file=_write(tmp_path, OFFLINE_DOTENV))
    assert settings.provider == "mock"
    assert settings.enable_live_llm is False
    assert settings.gemini_api_key is None
    assert settings.gemini_api_key_present is False
    assert settings.gemini_model == "gemini-3.8-flash"
    assert settings.gemini_timeout_seconds == 30


def test_cfg_002_supported_syntax(tmp_path: Path) -> None:
    content = (
        "# a comment\n"
        "\n"
        "export GEMINI_MODEL=model-a\n"
        'GEMINI_API_KEY="quoted-key-value"\n'
        "OPENAI_API_KEY='single-quoted'\n"
        "OPENAI_MODEL=plain # trailing comment\n"
        "AWRE_PROVIDER = mock\n"
    )
    settings = load_settings(env_file=_write(tmp_path, content))
    assert settings.gemini_model == "model-a"
    assert settings.gemini_api_key == "quoted-key-value"
    assert settings.openai_api_key == "single-quoted"
    assert settings.openai_model == "plain"
    assert settings.provider == "mock"


def test_cfg_002_equals_and_hash_inside_values_are_preserved(tmp_path: Path) -> None:
    content = 'GEMINI_API_KEY=abc=def#ghi\nOPENAI_API_KEY="has # hash"\n'
    settings = load_settings(env_file=_write(tmp_path, content))
    assert settings.gemini_api_key == "abc=def#ghi"
    assert settings.openai_api_key == "has # hash"


def test_cfg_003_bom_and_crlf_are_accepted(tmp_path: Path) -> None:
    raw = b"\xef\xbb\xbf" + OFFLINE_DOTENV.replace("\n", "\r\n").encode("utf-8")
    settings = load_settings(env_file=_write(tmp_path, raw))
    assert settings.gemini_model == "gemini-3.8-flash"
    assert settings.provider == "mock"
    assert settings.enable_live_llm is False
    assert settings.gemini_timeout_seconds == 30


def test_cfg_003_key_pasted_with_crlf_has_no_trailing_carriage_return(
    tmp_path: Path,
) -> None:
    raw = b"GEMINI_API_KEY=" + PLACEHOLDER_KEY.encode() + b"\r\nAWRE_PROVIDER=mock\r\n"
    settings = load_settings(env_file=_write(tmp_path, raw))
    assert settings.gemini_api_key == PLACEHOLDER_KEY


def test_cfg_004_malformed_line_reports_line_number_without_value(
    tmp_path: Path,
) -> None:
    secret_like = "this-must-not-appear-in-errors"
    path = _write(tmp_path, f"AWRE_PROVIDER=mock\nGEMINI_API_KEY {secret_like}\n")
    with pytest.raises(ConfigError) as excinfo:
        load_settings(env_file=path)
    assert "line 2" in str(excinfo.value)
    assert secret_like not in str(excinfo.value)


def test_cfg_004_invalid_key_name_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "1BAD=value-should-not-leak\n")
    with pytest.raises(ConfigError) as excinfo:
        load_settings(env_file=path)
    assert "line 1" in str(excinfo.value)
    assert "value-should-not-leak" not in str(excinfo.value)


def test_cfg_005_unterminated_quote_is_rejected_without_value(tmp_path: Path) -> None:
    path = _write(tmp_path, 'GEMINI_API_KEY="unterminated-secret\n')
    with pytest.raises(ConfigError) as excinfo:
        load_settings(env_file=path)
    assert "line 1" in str(excinfo.value)
    assert "unterminated-secret" not in str(excinfo.value)


def test_cfg_006_duplicate_key_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path, "GEMINI_API_KEY=\nGEMINI_MODEL=m\nGEMINI_API_KEY=second-value\n"
    )
    with pytest.raises(ConfigError) as excinfo:
        load_settings(env_file=path)
    message = str(excinfo.value)
    assert "GEMINI_API_KEY" in message
    assert "line 3" in message
    assert "second-value" not in message


def test_cfg_007_missing_dotenv_yields_offline_defaults(tmp_path: Path) -> None:
    settings = load_settings(env_file=tmp_path / "does-not-exist.env")
    assert settings.provider == "mock"
    assert settings.enable_live_llm is False
    assert settings.gemini_api_key is None
    assert settings.gemini_model is None
    assert settings.gemini_timeout_seconds == 30


def test_cfg_007_unreadable_dotenv_is_an_explicit_error(tmp_path: Path) -> None:
    directory = tmp_path / "dir.env"
    directory.mkdir()
    with pytest.raises(ConfigError):
        load_settings(env_file=directory)


def test_cfg_007_non_utf8_dotenv_is_an_explicit_error(tmp_path: Path) -> None:
    path = _write(tmp_path, b"GEMINI_MODEL=\xff\xfe\xfa\n")
    with pytest.raises(ConfigError):
        load_settings(env_file=path)


def test_cfg_008_process_environment_overrides_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write(tmp_path, "GEMINI_MODEL=from-file\nAWRE_ENABLE_LIVE_LLM=false\n")
    monkeypatch.setenv("GEMINI_MODEL", "from-process")
    monkeypatch.setenv("AWRE_ENABLE_LIVE_LLM", "true")
    settings = load_settings(env_file=path)
    assert settings.gemini_model == "from-process"
    assert settings.enable_live_llm is True


def test_cfg_009_blank_process_environment_falls_back_to_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write(
        tmp_path, f"GEMINI_API_KEY={PLACEHOLDER_KEY}\nGEMINI_MODEL=from-file\n"
    )
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GEMINI_MODEL", "   ")
    settings = load_settings(env_file=path)
    assert settings.gemini_api_key == PLACEHOLDER_KEY
    assert settings.gemini_model == "from-file"


def test_cfg_010_loading_does_not_mutate_process_environment(tmp_path: Path) -> None:
    path = _write(
        tmp_path, f"GEMINI_API_KEY={PLACEHOLDER_KEY}\nGEMINI_MODEL=from-file\n"
    )
    before = dict(os.environ)
    load_settings(env_file=path)
    assert dict(os.environ) == before
    assert "GEMINI_MODEL" not in os.environ


def test_cfg_011_awre_env_file_variable_selects_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _write(tmp_path, "GEMINI_MODEL=selected-by-variable\n")
    monkeypatch.setenv("AWRE_ENV_FILE", str(path))
    assert load_settings().gemini_model == "selected-by-variable"


def test_cfg_011_default_location_is_project_root_dotenv(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from awre import config

    monkeypatch.delenv("AWRE_ENV_FILE", raising=False)
    assert config.default_env_file() == REPO_ROOT / ".env"


def test_cfg_012_key_from_dotenv_is_redacted_in_repr(tmp_path: Path) -> None:
    settings = load_settings(
        env_file=_write(tmp_path, f"GEMINI_API_KEY={PLACEHOLDER_KEY}\n")
    )
    assert settings.gemini_api_key_present is True
    assert PLACEHOLDER_KEY not in repr(settings)
    assert PLACEHOLDER_KEY not in str(settings)
    assert "gemini_api_key=set" in repr(settings)


def test_cfg_013_build_provider_honours_dotenv_and_defaults_to_mock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, OFFLINE_DOTENV)))
    provider = build_provider()
    assert isinstance(provider, MockExtractionProvider)


def test_cfg_013_dotenv_alone_cannot_start_a_live_provider_without_opt_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = (
        f"AWRE_PROVIDER=gemini\nGEMINI_API_KEY={PLACEHOLDER_KEY}\nGEMINI_MODEL=m\n"
    )
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, content)))
    settings = load_settings()
    assert settings.provider == "gemini"
    assert settings.enable_live_llm is False


def test_cfg_016_invalid_typed_values_in_dotenv_are_explicit_errors(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="GEMINI_TIMEOUT_SECONDS"):
        load_settings(env_file=_write(tmp_path, "GEMINI_TIMEOUT_SECONDS=abc\n"))
    with pytest.raises(ValueError, match="GEMINI_TIMEOUT_SECONDS"):
        load_settings(env_file=_write(tmp_path, "GEMINI_TIMEOUT_SECONDS=0\n"))
    with pytest.raises(ValueError, match="AWRE_ENABLE_LIVE_LLM"):
        load_settings(env_file=_write(tmp_path, "AWRE_ENABLE_LIVE_LLM=maybe\n"))


def test_settings_type_is_exported() -> None:
    assert Settings.__name__ == "Settings"


# --- smoke test script configuration loading (offline, no network) ---------


def _load_smoke_module() -> ModuleType:
    path = REPO_ROOT / "scripts" / "gemini_smoke_test.py"
    spec = importlib.util.spec_from_file_location("gemini_smoke_test_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cfg_014_smoke_test_refuses_without_live_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    content = (
        f"GEMINI_API_KEY={PLACEHOLDER_KEY}\nGEMINI_MODEL=m\nAWRE_ENABLE_LIVE_LLM=true\n"
    )
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, content)))
    smoke = _load_smoke_module()
    assert smoke.main([]) == 2
    captured = capsys.readouterr()
    assert "--live" in captured.err
    assert PLACEHOLDER_KEY not in captured.out + captured.err


def test_cfg_014_smoke_test_refuses_when_dotenv_keeps_live_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    content = f"GEMINI_API_KEY={PLACEHOLDER_KEY}\nGEMINI_MODEL=m\nAWRE_ENABLE_LIVE_LLM=false\n"
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, content)))
    smoke = _load_smoke_module()
    assert smoke.main(["--live"]) == 2
    captured = capsys.readouterr()
    assert "AWRE_ENABLE_LIVE_LLM" in captured.err
    assert PLACEHOLDER_KEY not in captured.out + captured.err


def test_cfg_014_smoke_test_refuses_without_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    content = "GEMINI_API_KEY=\nGEMINI_MODEL=m\nAWRE_ENABLE_LIVE_LLM=true\n"
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, content)))
    smoke = _load_smoke_module()
    assert smoke.main(["--live"]) == 2
    assert "GEMINI_API_KEY is not configured" in capsys.readouterr().err


def test_cfg_014_smoke_test_reports_invalid_dotenv_explicitly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, "not a valid line\n")))
    smoke = _load_smoke_module()
    assert smoke.main(["--live"]) == 2
    assert "line 1" in capsys.readouterr().err


class _StopBeforeNetwork(Exception):
    pass


def test_cfg_015_smoke_test_passes_dotenv_settings_to_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    content = (
        f"GEMINI_API_KEY={PLACEHOLDER_KEY}\n"
        "GEMINI_MODEL=model-from-dotenv\n"
        "GEMINI_TIMEOUT_SECONDS=17\n"
        "AWRE_PROVIDER=mock\n"
        "AWRE_ENABLE_LIVE_LLM=true\n"
    )
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, content)))
    smoke = _load_smoke_module()
    captured: dict[str, object] = {}

    class FakeProvider:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    class FakePipeline:
        def __init__(self, provider: object) -> None:
            captured["pipeline_provider"] = provider

        def run(self, *args: object, **kwargs: object) -> None:
            raise _StopBeforeNetwork

    monkeypatch.setattr(smoke, "GeminiExtractionProvider", FakeProvider)
    monkeypatch.setattr(smoke, "FoundationPipeline", FakePipeline)
    with pytest.raises(_StopBeforeNetwork):
        smoke.main(["--live"])
    assert captured["api_key"] == PLACEHOLDER_KEY
    assert captured["model"] == "model-from-dotenv"
    assert captured["timeout_seconds"] == 17
    assert captured["enable_live"] is True
    assert os.environ.get("GEMINI_API_KEY") is None


def test_cfg_017_smoke_test_prints_all_six_invoice_values_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Offline: the live provider class is replaced by the deterministic mock.
    # Expected lines are written literally, not derived from the script.
    content = (
        f"GEMINI_API_KEY={PLACEHOLDER_KEY}\nGEMINI_MODEL=m\nAWRE_ENABLE_LIVE_LLM=true\n"
    )
    monkeypatch.setenv("AWRE_ENV_FILE", str(_write(tmp_path, content)))
    smoke = _load_smoke_module()

    class OfflineStandIn(MockExtractionProvider):
        def __init__(self, **_kwargs: object) -> None:
            super().__init__("success_invoice")

    monkeypatch.setattr(smoke, "GeminiExtractionProvider", OfflineStandIn)
    assert smoke.main(["--live"]) == 0
    out = capsys.readouterr().out
    for line in (
        "invoice_id: INV-2001",
        "vendor_name: Northwind Demo Supplies LLC",
        "invoice_date: 2026-02-01",
        "currency: USD",
        "total_amount: 1250.00",
        "contract_reference: CTR-1001",
        "verification_outcome: VERIFIED_WITHIN_SUPPORTED_SCOPE",
    ):
        assert line in out.splitlines()
    assert PLACEHOLDER_KEY not in out
