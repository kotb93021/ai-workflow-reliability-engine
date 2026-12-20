"""API-051: the offline API demonstration script, run as a real subprocess.

The script starts real local servers, so this test also proves that they are stopped and that the
temporary database and logs are removed.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "offline_api_demo.py"


def test_api_051_the_offline_demo_passes_stops_its_servers_and_leaves_nothing_behind(
    tmp_path: Path,
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("GEMINI_", "GOOGLE_"))
    }
    env.update(
        {
            "TMP": str(scratch),
            "TEMP": str(scratch),
            "TMPDIR": str(scratch),
            "AWRE_ENV_FILE": str(tmp_path / "no.env"),
        }
    )

    completed = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    output = completed.stdout

    assert completed.returncode == 0, output[-2000:] + completed.stderr[-2000:]
    assert output.startswith("SIMULATED OFFLINE DEMO")
    assert "FAIL" not in output
    assert re.search(r"checks passed: \d+\s+failed: 0", output)
    headings = re.findall(r"^== (\d)\. ", output, flags=re.MULTILINE)
    assert headings == [
        str(n) for n in range(1, 10)
    ]  # the nine documented scenarios, in order
    assert output.count("server listening on http://127.0.0.1:") == 1
    assert "server 1 stopped (port closed): False" in output
    assert "server 2 stopped (port closed): False" in output
    assert (
        list(scratch.iterdir()) == []
    )  # temporary database, uploads and logs are gone


def test_api_051_the_demo_script_never_loads_settings_or_a_dotenv_file() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "load_settings" not in source
    assert "read_dotenv" not in source
    assert "GEMINI_API_KEY" not in source
    assert 'AWRE_API_MODE": "offline"' in source
