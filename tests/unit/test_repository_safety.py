"""Repository safety checks for secrets placeholders and ignore rules."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_env_example_contains_placeholders_only() -> None:
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=" in text
    assert "OPENAI_MODEL=" in text
    assert "GEMINI_API_KEY=" in text
    assert "GEMINI_MODEL=" in text
    assert "AWRE_PROVIDER=mock" in text
    assert "AWRE_ENABLE_LIVE_LLM=false" in text
    for line in text.splitlines():
        if line.startswith("OPENAI_API_KEY="):
            assert line == "OPENAI_API_KEY="
        if line.startswith("OPENAI_MODEL="):
            assert line == "OPENAI_MODEL="
        if line.startswith("GEMINI_API_KEY="):
            assert line == "GEMINI_API_KEY="
        if line.startswith("GEMINI_MODEL="):
            assert line == "GEMINI_MODEL="


def test_gitignore_excludes_secrets_venv_caches_and_local_databases() -> None:
    text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in [".env", ".venv/", "__pycache__/", "*.sqlite3", "*.db"]:
        assert pattern in text


def test_dotenv_file_is_not_present_in_workspace() -> None:
    assert not (REPO_ROOT / ".env").exists()
