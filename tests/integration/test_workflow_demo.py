"""WF-040: the offline end-to-end workflow demo.

The expected summary is written out here as literals. The demo's own expectation table is
not reused, so a wrong expectation in the demo cannot make this test agree with it.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

# step, routing outcome, idempotency outcome, retry eligible, registry size, review items, provider calls
EXPECTED_SUMMARY = [
    ("1", "READY_FOR_HUMAN_REVIEW", "FIRST_EXECUTION", "False", "1", "1", "2"),
    ("2", "SOURCE_VERIFICATION_REQUIRED", "FIRST_EXECUTION", "False", "1", "2", "2"),
    ("3", "BUSINESS_EXCEPTION", "FIRST_EXECUTION", "False", "2", "3", "2"),
    ("4", "DUPLICATE_BLOCKED", "FIRST_EXECUTION", "False", "2", "3", "2"),
    ("5", "DUPLICATE_BLOCKED", "FIRST_EXECUTION", "False", "2", "3", "2"),
    ("6", "DUPLICATE_CONFLICT", "FIRST_EXECUTION", "False", "2", "4", "2"),
    ("7", "RETRYABLE_FAILURE", "NOT_RECORDED", "True", "2", "4", "2"),
    ("8", "IDEMPOTENT_REPLAY", "REPLAYED", "False", "2", "4", "0"),
    ("9", "IDEMPOTENCY_CONFLICT", "KEY_CONFLICT", "False", "2", "4", "0"),
    ("10", "IDEMPOTENCY_CONFLICT", "KEY_CONFLICT", "False", "2", "4", "0"),
]


def _load_demo():
    path = REPO_ROOT / "scripts" / "offline_workflow_demo.py"
    spec = importlib.util.spec_from_file_location("workflow_demo_under_test", path)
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
    demo = _load_demo()
    code = demo.main()
    return code, capsys.readouterr().out


def _summary_rows(output: str) -> list[tuple[str, ...]]:
    section = output.split("Summary\n" + "=" * 78 + "\n", 1)[1]
    rows = []
    for line in section.splitlines()[1:]:
        if not line.strip():
            break
        rows.append(tuple(line.split()))
    return rows


def _normalized(output: str) -> str:
    output = re.sub(r"duration: \d+ ms", "duration: N ms", output)
    return re.sub(r"\b[0-9a-f]{12}\.\.\.", "<id>...", output)


def test_wf_040_demo_runs_offline_is_labeled_simulated_and_matches_independent_expectations(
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
    # Per-step evidence the assignment asks the demo to show.
    for label in (
        "REGISTRY SIZE AFTER:",
        "REVIEW ITEMS AFTER:",
        "PROVIDER CALLS:",
        "retry eligible:",
        "reason codes:",
    ):
        assert output.count(label) == 10
    assert (
        output.count("replay reference:") == 3
    )  # the replay and the two key conflicts
    assert "financial_approval=False payment_action=False" in output
    assert "financial_approval=True" not in output
    assert "payment_action=True" not in output


def test_wf_040_demo_output_is_reproducible_apart_from_ids_and_timings(
    capsys: pytest.CaptureFixture[str],
) -> None:
    first_code, first = _run(capsys)
    second_code, second = _run(capsys)

    assert first_code == second_code == 0
    assert _normalized(first) == _normalized(second)


def test_wf_040_demo_makes_no_live_provider_dependency() -> None:
    source = (REPO_ROOT / "scripts" / "offline_workflow_demo.py").read_text(
        encoding="utf-8"
    )
    assert "gemini" not in source.lower().replace("not gemini output", "")
    assert "environ" not in source
    assert "getenv" not in source
