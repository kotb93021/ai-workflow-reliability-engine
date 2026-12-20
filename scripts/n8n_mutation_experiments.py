"""Controlled mutation experiments for the AWRE n8n workflow (Day 003 Task 003, REQ-059).

Each experiment copies the exported workflow, injects ONE deliberate defect, imports that copy into
a fresh isolated n8n and runs the real n8n runtime test suite against it, then records which tests
failed. A control run with the unmodified workflow is made first. The committed workflow file is
never edited: its SHA-256 is recorded before and after, and the run fails if it changed.

    .\\.venv\\Scripts\\python.exe scripts\\n8n_mutation_experiments.py --evidence docs\\verification\\evidence\\n8n-mutation-experiments.json

For every mutation the script also drives the mutated workflow by hand through a short scenario and
reads the AWRE database independently, so the report says what the defective automation actually did
and which AWRE safeguard (if any) still stopped a bad outcome.

Claims are limited to the experiments listed here. They are not a measure of overall test quality.
Exit code 0 only if the control passed, every mutation made the suite fail, every test that was
expected to catch the mutation did fail, and the committed workflow is byte-identical afterwards.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "integrations" / "n8n"))
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))

import httpx  # noqa: E402
import stack  # noqa: E402
from tests.n8n_support import StubBackend, StubReply, v1_success  # noqa: E402

WORKFLOW = stack.WORKFLOW_FILE
SAMPLES = REPO_ROOT / "samples"
CONTRACT = SAMPLES / "contracts" / "valid-contract-001.txt"
MATCHING = SAMPLES / "invoices" / "matching-invoice-001.txt"
OVERBILLED = SAMPLES / "invoices" / "amount-discrepancy-invoice-001.txt"
MISREAD = SAMPLES / "invoices" / "api-demo-misread-total-001.txt"
RUNTIME_TEST = "tests/integration/test_n8n_runtime.py"


def matches(failed_name: str, expected: str) -> bool:
    """A parametrized test fails as ``name[case]``; an expected entry without ``[`` covers every case."""

    return failed_name == expected or failed_name.startswith(expected + "[")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ----------------------------------------------------------------------------- mutations


def replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise SystemExit(
            f"mutation anchor found {source.count(old)} times (expected exactly once): {old!r}"
        )
    return source.replace(old, new)


def mutate_code(node: str, old: str, new: str) -> Callable[[dict[str, Any]], None]:
    def apply(workflow: dict[str, Any]) -> None:
        target = next(n for n in workflow["nodes"] if n["name"] == node)
        target["parameters"]["jsCode"] = replace_once(
            target["parameters"]["jsCode"], old, new
        )

    return apply


def mutate_key_header(workflow: dict[str, Any]) -> None:
    target = next(
        n for n in workflow["nodes"] if n["name"] == "Forward Documents to AWRE"
    )
    header = target["parameters"]["headerParameters"]["parameters"][0]
    assert header["value"] == "={{ $json.idempotencyKey }}"
    header["value"] = (
        "={{ $json.idempotencyKey + '-' + $now.toMillis() }}"  # a NEW key on every submission
    )


MUTATIONS: list[dict[str, Any]] = [
    {
        "id": "A",
        "title": "route every HTTP 200 to the READY_FOR_HUMAN_REVIEW branch",
        "apply": mutate_code(
            "Normalize AWRE Response",
            "return make(d.outcome, status, {",
            "return make('READY_FOR_HUMAN_REVIEW', status, {",
        ),
        "must_fail": [
            "test_n8n_008_an_http_200_business_exception_never_enters_the_normal_branch",
            "test_n8n_009_source_verification_required_routes_to_source_correction",
            "test_n8n_010_an_exact_duplicate_is_blocked_and_processing_stops",
            "test_n8n_011_a_conflicting_duplicate_is_routed_to_conflict_review",
            "test_n8n_012_a_replay_is_a_stored_result_that_references_the_original",
        ],
    },
    {
        "id": "B",
        "title": "replace the incoming Idempotency-Key with a newly generated key on every submission",
        "apply": mutate_key_header,
        "must_fail": [
            "test_n8n_006_the_idempotency_key_is_forwarded_unchanged",
            "test_n8n_006_the_key_stored_by_awre_is_the_key_that_was_sent",
            "test_n8n_012_a_replay_is_a_stored_result_that_references_the_original",
            "test_n8n_013_reusing_a_key_for_different_documents_is_a_request_conflict",
            "test_n8n_014_a_changed_contract_under_the_same_key_is_detected_and_changes_nothing",
            "test_n8n_020_an_uncertain_commit_is_retried_with_the_same_key_and_replays_the_stored_result",
            "test_n8n_024_a_replay_and_a_key_conflict_cause_no_extra_provider_call",
        ],
    },
    {
        "id": "C",
        "title": "treat an unknown AWRE outcome as success",
        "apply": mutate_code(
            "Normalize AWRE Response",
            "if (!SUCCESS_OUTCOMES.includes(d.outcome)) return invalid(status, 'UNKNOWN_OUTCOME');",
            "if (!SUCCESS_OUTCOMES.includes(d.outcome)) return make('READY_FOR_HUMAN_REVIEW', status, { outcome: d.outcome });",
        ),
        "must_fail": [
            "test_n8n_021_an_unknown_or_misplaced_outcome_in_an_http_200_is_rejected",
            "test_n8n_021_a_missing_outcome_is_rejected",
        ],
    },
    {
        "id": "D",
        "title": "stop checking that financial_approval and payment_action are false",
        "apply": mutate_code(
            "Normalize AWRE Response",
            "if (d.financial_approval !== false || d.payment_action !== false) return invalid(status, 'APPROVAL_FLAG_NOT_FALSE');",
            "",
        ),
        "must_fail": [
            "test_n8n_022_a_malformed_backend_reply_is_rejected_and_never_routed[approval_true]",
            "test_n8n_022_a_malformed_backend_reply_is_rejected_and_never_routed[payment_true]",
            "test_n8n_022_a_malformed_backend_reply_is_rejected_and_never_routed[approval_missing]",
            "test_n8n_022_a_malformed_backend_reply_is_rejected_and_never_routed[payment_missing]",
            "test_n8n_022_a_malformed_backend_reply_is_rejected_and_never_routed[approval_string]",
            "test_n8n_022_a_malformed_backend_reply_is_rejected_and_never_routed[approval_zero]",
        ],
    },
]


# ------------------------------------------------------------------------ test execution


def run_suite(workflow: Path, junit: Path) -> tuple[int, list[str], int, int]:
    env = {**os.environ, "AWRE_N8N_WORKFLOW": str(workflow)}
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-m",
        "n8n_runtime",
        RUNTIME_TEST,
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit}",
    ]
    completed = subprocess.run(
        command, cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False
    )
    tree = ET.parse(junit)
    failed, total = [], 0
    for case in tree.iter("testcase"):
        total += 1
        if case.find("failure") is not None or case.find("error") is not None:
            failed.append(case.get("name") or "")
    return completed.returncode, failed, total, total - len(failed)


# --------------------------------------------------------------- manual observation per mutation


def read(db: Path, sql: str) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in connection.execute(sql)]
    finally:
        connection.close()


def post(config: Any, key: str, invoice: Path) -> dict[str, Any]:
    files = {
        "contract": ("c.txt", CONTRACT.read_bytes(), "text/plain"),
        "invoice": ("i.txt", invoice.read_bytes(), "text/plain"),
    }
    response = httpx.post(
        config.webhook_url, files=files, headers={"Idempotency-Key": key}, timeout=90
    )
    body = response.json()
    return {
        "http": response.status_code,
        "branch": body.get("branch"),
        "outcome": (body.get("awre") or {}).get("outcome"),
        "invalid_reason": (body.get("awre") or {}).get("invalid_reason"),
    }


def observe(mutation_id: str, workflow: Path, root: Path) -> dict[str, Any]:
    """Drive the mutated workflow by hand and read AWRE's database independently."""

    workdir = Path(tempfile.mkdtemp(prefix="awre-mutation-"))
    db = workdir / "observe.db"
    state = root / f"observe-{mutation_id}"
    if state.exists():
        shutil.rmtree(state)
    config = stack.StackConfig(state_root=state, awre_database=db, n8n_port=15990)
    result: dict[str, Any] = {}
    try:
        if mutation_id in ("A", "B"):
            stack.start_awre(config)
        stack.start_n8n(config, workflow=workflow)
        if mutation_id == "A":
            result["business_exception_request"] = post(config, "obs-a-1", OVERBILLED)
            result["misread_request"] = post(config, "obs-a-2", MISREAD)
            result["workflow_rows"] = read(
                db,
                "SELECT routing_outcome FROM workflow_executions ORDER BY idempotency_key",
            )
        elif mutation_id == "B":
            result["first_submission"] = post(config, "obs-b", MATCHING)
            result["second_submission_same_key"] = post(config, "obs-b", MATCHING)
            result["stored_idempotency_keys"] = [
                r[0]
                for r in read(
                    db,
                    "SELECT idempotency_key FROM workflow_executions ORDER BY idempotency_key",
                )
            ]
            result["stored_outcomes"] = [
                r[0]
                for r in read(
                    db,
                    "SELECT routing_outcome FROM workflow_executions ORDER BY idempotency_key",
                )
            ]
            result["invoice_records"] = read(
                db, "SELECT COUNT(*) FROM invoice_records"
            )[0][0]
            result["review_items"] = read(db, "SELECT COUNT(*) FROM review_items")[0][0]
        elif mutation_id == "C":
            with StubBackend(StubReply(200, v1_success(outcome="APPROVED"))):
                result["backend_says_outcome_APPROVED"] = post(
                    config, "obs-c", MATCHING
                )
        elif mutation_id == "D":
            with StubBackend(StubReply(200, v1_success(financial_approval=True))):
                result["backend_says_financial_approval_true"] = post(
                    config, "obs-d", MATCHING
                )
    finally:
        stack.stop_all(config)
        shutil.rmtree(workdir, ignore_errors=True)
    return result


SAFEGUARDS = {
    "A": "Not applicable: AWRE stored the correct outcome for every request (see workflow_rows); only the automation's routing was wrong, so a caller would have been told 'human review' for a business exception.",
    "B": "AWRE's own duplicate detection: the invoice registry (content hash and business identity) classified the resubmitted invoice as an exact duplicate, so exactly one invoice record and one review item exist. AWRE's idempotency replay did NOT protect, because each submission carried a different key.",
    "C": "No AWRE safeguard is involved: the stub backend is the only source of the unknown outcome. The workflow's fail-closed check is the only protection, and the mutated workflow reported a success for an outcome nobody defined.",
    "D": "No AWRE safeguard is involved: AWRE never sends a true approval flag (the database CHECK constraints force both flags to 0). The workflow check is a second line of defence against a faulty or substituted backend.",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--evidence", help="write a JSON record of the experiments to this file"
    )
    parser.add_argument("--only", help="comma-separated mutation ids (default: all)")
    args = parser.parse_args(argv)

    before = sha(WORKFLOW)
    root = REPO_ROOT / "runtime" / "n8n" / "mutations"
    root.mkdir(parents=True, exist_ok=True)
    selected = [
        m for m in MUTATIONS if not args.only or m["id"] in args.only.split(",")
    ]
    records: list[dict[str, Any]] = []
    ok = True

    print("Control run (unmodified workflow)")
    code, failed, total, passed = run_suite(WORKFLOW, root / "control.xml")
    print(
        f"  pytest exit code {code}; {passed} of {total} runtime tests passed; failures: {failed or 'none'}"
    )
    control = {"exit_code": code, "tests": total, "passed": passed, "failed": failed}
    ok &= code == 0

    for mutation in selected:
        print(f"\nMutation {mutation['id']}: {mutation['title']}")
        workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
        mutation["apply"](workflow)
        path = root / f"mutation-{mutation['id']}.json"
        path.write_text(
            json.dumps(workflow, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        code, failed, total, passed = run_suite(
            path, root / f"mutation-{mutation['id']}.xml"
        )
        missing = [
            name
            for name in mutation["must_fail"]
            if not any(matches(f, name) for f in failed)
        ]
        extra = [
            f
            for f in failed
            if not any(matches(f, name) for name in mutation["must_fail"])
        ]
        print(
            f"  pytest exit code {code}; {len(failed)} of {total} runtime tests failed"
        )
        print(
            f"  expected failures that did fail: {len(mutation['must_fail']) - len(missing)} of {len(mutation['must_fail'])}"
        )
        if missing:
            print(f"  NOT DETECTED: {missing}")
        print("  failed tests: " + "; ".join(failed))
        observation = observe(mutation["id"], path, root)
        print(
            "  observed behavior of the mutated workflow: "
            + json.dumps(observation, default=str)
        )
        print("  safeguard: " + SAFEGUARDS[mutation["id"]])
        detected = code != 0 and not missing
        ok &= detected
        records.append(
            {
                "id": mutation["id"],
                "mutation": mutation["title"],
                "pytest_exit_code": code,
                "tests_run": total,
                "failed_tests": failed,
                "expected_failures": mutation["must_fail"],
                "expected_but_passed": missing,
                "other_failures": extra,
                "observed_behavior": observation,
                "safeguard": SAFEGUARDS[mutation["id"]],
                "detected": detected,
            }
        )

    after = sha(WORKFLOW)
    restored = before == after
    print(
        f"\nCommitted workflow SHA-256 before {before[:16]}... after {after[:16]}...  restored/unchanged: {restored}"
    )
    ok &= restored
    if args.evidence:
        target = Path(args.evidence)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(
                {
                    "control": control,
                    "mutations": records,
                    "workflow_sha256_before": before,
                    "workflow_sha256_after": after,
                    "workflow_unchanged": restored,
                },
                indent=2,
                default=str,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"Evidence written to {target}")
    print("RESULT: " + ("every mutation was detected" if ok else "FAILED (see above)"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
