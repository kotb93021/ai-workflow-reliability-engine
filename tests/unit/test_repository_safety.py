"""Repository safety checks for secrets placeholders and ignore rules."""

from __future__ import annotations

import subprocess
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


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_dotenv_is_ignored_untracked_and_never_in_history() -> None:
    # A local .env may exist in the working tree (REQ-015), but Git must never
    # track it, must ignore it, and it must not appear in any commit.
    ignored = _git("check-ignore", "--quiet", ".env")
    assert ignored.returncode == 0, ".env is not ignored by Git"
    tracked = _git("ls-files", "--", ".env")
    assert tracked.returncode == 0
    assert tracked.stdout.strip() == ""
    history = _git("log", "--all", "--oneline", "--", ".env")
    assert history.returncode == 0
    assert history.stdout.strip() == ""


def test_env_example_stays_trackable() -> None:
    assert _git("check-ignore", "--quiet", ".env.example").returncode == 1
    assert _git("ls-files", "--error-unmatch", ".env.example").returncode == 0


def test_gitattributes_pins_lf_so_windows_autocrlf_cannot_change_fixtures() -> None:
    text = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "* text=auto eol=lf" in text
    assert "*.pdf binary" in text


def test_text_fixtures_have_no_crlf_in_working_tree() -> None:
    offenders: list[str] = []
    for root in (REPO_ROOT / "samples", REPO_ROOT / "tests" / "fixtures"):
        for path in sorted(root.rglob("*")):
            if path.is_file() and b"\r\n" in path.read_bytes():
                offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == []
