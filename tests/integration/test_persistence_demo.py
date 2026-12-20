"""PER-041: the offline persistence demo.

The expected summary is written out here as literals. The demo's own expectation table is not
reused, so a wrong expectation in the demo cannot make this test agree with it.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# step, outcome, idempotency, retry, (invoices, workflow results, review items), provider calls
EXPECTED_SUMMARY = [
    ("1", "READY_FOR_HUMAN_REVIEW", "FIRST_EXECUTION", "False", (1, 1, 1), 2),
    ("2", "RELOADED_EQUAL", "-", "-", (1, 1, 1), 0),
    ("3", "DUPLICATE_BLOCKED", "FIRST_EXECUTION", "False", (1, 2, 1), 2),
    ("4", "IDEMPOTENT_REPLAY", "REPLAYED", "False", (1, 2, 1), 0),
    ("5", "IDEMPOTENCY_CONFLICT", "KEY_CONFLICT", "False", (1, 2, 1), 0),
    ("6", "RETRYABLE_FAILURE", "NOT_RECORDED", "True", (1, 2, 1), 2),
    ("7", "BUSINESS_EXCEPTION", "FIRST_EXECUTION", "False", (2, 3, 2), 2),
    ("8", "RETRYABLE_FAILURE", "NOT_RECORDED", "True", (3, 4, 3), 2),
    ("9", "IDEMPOTENT_REPLAY", "REPLAYED", "False", (3, 4, 3), 0),
    ("10", "ONE_REGISTERED_THREE_BLOCKED", "-", "-", (4, 8, 4), 8),
]

ROW = re.compile(r"^(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+\((\d+), (\d+), (\d+)\)\s+(\d+)$")


def _load_demo():  # noqa: ANN202
    path = REPO_ROOT / "scripts" / "offline_persistence_demo.py"
    spec = importlib.util.spec_from_file_location("persistence_demo_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = (
        module  # dataclasses resolve string annotations through sys.modules
    )
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[spec.name]
        raise
    return module


def _run(capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    code = _load_demo().main()
    return code, capsys.readouterr().out


def _summary_rows(output: str) -> list[tuple]:
    section = output.split("Summary\n" + "=" * 78 + "\n", 1)[1]
    rows = []
    for line in section.splitlines()[1:]:
        if not line.strip():
            break
        match = ROW.match(line)
        assert match is not None, line
        step, outcome, idem, retry, a, b, c, calls = match.groups()
        rows.append((step, outcome, idem, retry, (int(a), int(b), int(c)), int(calls)))
    return rows


def _normalized(output: str) -> str:
    return re.sub(r"\b[0-9a-f]{12}\.\.\.", "<id>...", output)


def test_per_041_demo_runs_offline_is_labeled_simulated_and_matches_independent_expectations(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    code, output = _run(capsys)

    assert code == 0
    assert "SIMULATED" in output
    assert "not Gemini output" in output
    assert "No API key is used" in output
    assert "All steps matched the independently written expectations: yes" in output
    assert _summary_rows(output) == EXPECTED_SUMMARY
    assert output.count("as expected:         yes") == 10
    assert "as expected:         NO" not in output
    assert "integrity_check:        ok" in output
    assert "foreign_key_violations: 0" in output
    assert output.count("PROVIDER CALLS:") == 10
    assert "financial_approval=True" not in output
    assert "payment_action=True" not in output


def test_per_041_demo_cleans_up_its_temporary_database(
    capsys: pytest.CaptureFixture[str],
) -> None:
    temp_root = Path(tempfile.gettempdir())
    before = {p.name for p in temp_root.glob("awre-persistence-demo-*")}
    code, output = _run(capsys)
    after = {p.name for p in temp_root.glob("awre-persistence-demo-*")}

    assert code == 0
    assert "Temporary database removed: yes" in output
    assert after == before  # nothing the demo created is left behind


def test_per_041_demo_output_is_reproducible_apart_from_ids(
    capsys: pytest.CaptureFixture[str],
) -> None:
    first_code, first = _run(capsys)
    second_code, second = _run(capsys)

    assert first_code == second_code == 0
    # Concurrent step 10 lists outcomes sorted, so it is stable too. Only generated ids differ.
    assert _normalized(first) == _normalized(second)


def test_per_041_demo_makes_no_live_provider_dependency() -> None:
    source = (REPO_ROOT / "scripts" / "offline_persistence_demo.py").read_text(
        encoding="utf-8"
    )
    assert "gemini" not in source.lower().replace("not gemini output", "")
    assert "environ" not in source
    assert "getenv" not in source
    assert "socket" not in source
    assert (
        "urllib" not in source
        and "requests" not in source
        and "http" not in source.replace("https", "")
    )
