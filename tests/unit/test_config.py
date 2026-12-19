"""Unit tests for local settings loading."""

from __future__ import annotations

from awre.config import load_settings


def test_settings_repr_does_not_include_secret_value(monkeypatch: object) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "placeholder-not-a-real-secret")  # type: ignore[attr-defined]
    monkeypatch.setenv("OPENAI_MODEL", "example-model")  # type: ignore[attr-defined]
    settings = load_settings()
    rendered = repr(settings)
    assert settings.openai_api_key_present is True
    assert "placeholder-not-a-real-secret" not in rendered
    assert "openai_api_key=set" in rendered
    assert settings.openai_model == "example-model"


def test_blank_environment_values_are_treated_as_unset(monkeypatch: object) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "  ")  # type: ignore[attr-defined]
    monkeypatch.delenv("OPENAI_MODEL", raising=False)  # type: ignore[attr-defined]
    settings = load_settings()
    assert settings.openai_api_key is None
    assert settings.openai_model is None
    assert "openai_api_key=unset" in repr(settings)
