#!/usr/bin/env python3
"""Targeted reliability mutations for Day 004 Task 002 (REQ-075).

Mutations are applied to a temporary copy of ``src/awre``. The working tree is
not modified. Each experiment records the mutation, the observed behavior, and
the SHA-256 of the original files before and after the run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src" / "awre"

MUTATIONS = {
    "routing": (
        SRC / "workflows" / "routing.py",
        "        if business_outcome is BusinessOutcome.BUSINESS_EXCEPTION:\n"
        "            return RoutingDecision(\n"
        "                RoutingOutcome.BUSINESS_EXCEPTION,\n"
        '                _unique(["BUSINESS_RULE_VIOLATION", *business_codes, *dedup_codes]),\n'
        "                make_exception(\n"
        "                    ExceptionCategory.BUSINESS_RULE_VIOLATION,\n"
        "                    WorkflowStage.BUSINESS_VALIDATION,\n"
        '                    "BUSINESS_RULE_VIOLATION",\n'
        "                ),\n"
        "                WorkflowStage.BUSINESS_VALIDATION,\n"
        "            )\n",
        "        if business_outcome is BusinessOutcome.BUSINESS_EXCEPTION:\n"
        "            return RoutingDecision(\n"
        "                RoutingOutcome.READY_FOR_HUMAN_REVIEW,\n"
        '                _unique(["BUSINESS_RULES_PASSED", *dedup_codes]),\n'
        "                None,\n"
        "                WorkflowStage.ROUTING,\n"
        "            )\n",
    ),
    "invariants": (
        SRC / "workflows" / "models.py",
        "        if outcome is RoutingOutcome.READY_FOR_HUMAN_REVIEW:\n"
        "            if business is not BusinessOutcome.BUSINESS_RULES_PASSED or (\n"
        "                dedup is not DuplicateClassification.NEW_INVOICE\n"
        "            ):\n"
        "                raise ValueError(\n"
        '                    "READY_FOR_HUMAN_REVIEW requires passed business rules and a NEW_INVOICE classification"\n'
        "                )\n",
        "        if outcome is RoutingOutcome.READY_FOR_HUMAN_REVIEW:\n"
        "            pass\n",
    ),
    "sql_update": (
        SRC / "persistence" / "reviews.py",
        '                    "WHERE review_item_id = ? AND version = ?",\n'
        "                    (\n"
        "                        plan.new_state.value,\n"
        "                        plan.new_version,\n"
        "                        decided_at,\n"
        "                        review_item_id,\n"
        "                        current.version,\n"
        "                    ),\n",
        '                    "WHERE review_item_id = ?",\n'
        "                    (\n"
        "                        plan.new_state.value,\n"
        "                        plan.new_version,\n"
        "                        decided_at,\n"
        "                        review_item_id,\n"
        "                    ),\n",
    ),
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


PROBE = r"""
import json, sqlite3, sys, tempfile
from pathlib import Path
from tests.workflow_helpers import OVERBILLED, build_harness
from awre.workflows.models import WorkflowResult
from awre.workflows.routing import RoutingInputs, decide
from awre.workflows.states import RoutingOutcome

kind = sys.argv[1]
out = {}
if kind in {"routing", "combined", "invariants", "control"}:
    harness = build_harness()
    over = harness.run(invoice=OVERBILLED, key="mut-over")
    decision = decide(RoutingInputs(
        business_report=over.business_report,
        deduplication_report=over.deduplication_report,
    ))
    out["router_outcome"] = decision.outcome.value
    out["workflow_outcome"] = over.routing_outcome.value
    fields = {name: getattr(over, name) for name in WorkflowResult.model_fields}
    fields["routing_outcome"] = RoutingOutcome.READY_FOR_HUMAN_REVIEW
    fields["retry_eligible"] = False
    fields["exception"] = None
    try:
        WorkflowResult(**fields)
        out["invariant_rejected_forged_ready"] = False
    except Exception as error:
        out["invariant_rejected_forged_ready"] = True
        out["invariant_error"] = type(error).__name__
if kind in {"sql", "control"}:
    from tests.api_helpers import ApiEnv, submit
    from awre.persistence import open_stores
    from awre.reviews import ReviewDisposition, StaleReviewVersionError

    folder = tempfile.TemporaryDirectory()
    env = ApiEnv(Path(folder.name))
    with env.client() as client:
        created = submit(client, "mut-sql")
        review_id = created.json()["data"]["review"]["review_item_id"]
    stores = open_stores(env.db)
    real_execute = stores.session.execute
    bumped = {"done": False}

    def execute(sql, params=()):
        result = real_execute(sql, params)
        if (
            not bumped["done"]
            and isinstance(sql, str)
            and "FROM review_states" in sql
            and sql.lstrip().upper().startswith("SELECT")
        ):
            real_execute(
                "UPDATE review_states SET version = 2 WHERE review_item_id = ?",
                (review_id,),
            )
            bumped["done"] = True
        return result

    stores.session.execute = execute  # type: ignore[method-assign]
    try:
        stores.reviews.decide(review_id, ReviewDisposition.ACKNOWLEDGE, None, 1)
        out["decide_after_intervening_version_bump"] = "recorded"
    except StaleReviewVersionError:
        out["decide_after_intervening_version_bump"] = "stale"
    except Exception as error:
        out["decide_after_intervening_version_bump"] = "crash:" + type(error).__name__
    finally:
        stores.close()
    connection = sqlite3.connect(env.db)
    row = connection.execute(
        "SELECT state, version FROM review_states WHERE review_item_id = ?",
        (review_id,),
    ).fetchone()
    decisions = connection.execute("SELECT COUNT(*) FROM review_decisions").fetchone()[0]
    connection.close()
    out["state_after_decide"] = [row[0], row[1]]
    out["decision_count"] = decisions
    folder.cleanup()
print(json.dumps(out))
"""


def run_probe(kind: str, src_root: Path) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(src_root) + os.pathsep + str(REPO_ROOT)
    completed = subprocess.run(
        [sys.executable, "-c", PROBE, kind],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "exit_code": completed.returncode,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip()[-2000:],
        "parsed": json.loads(completed.stdout) if completed.returncode == 0 else None,
    }


def apply_mutation(copy_root: Path, name: str) -> None:
    original, old, new = MUTATIONS[name]
    relative = original.relative_to(SRC)
    target = copy_root / "awre" / relative
    text = target.read_text(encoding="utf-8")
    if old not in text:
        raise RuntimeError(f"mutation {name} did not find its anchor")
    text = text.replace(old, new, 1)
    target.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--evidence",
        type=Path,
        default=REPO_ROOT
        / "docs"
        / "verification"
        / "evidence"
        / "day-004-quality-mutations.json",
    )
    args = parser.parse_args()
    watched = [item[0] for item in MUTATIONS.values()]
    before = {str(path.relative_to(REPO_ROOT)): sha256(path) for path in watched}
    results = {"control": run_probe("control", REPO_ROOT / "src")}
    with tempfile.TemporaryDirectory(prefix="awre-mut-") as folder:
        copy_root = Path(folder) / "src"
        for name, kind in (
            ("routing", "routing"),
            ("invariants", "invariants"),
            ("sql_update", "sql"),
        ):
            if copy_root.exists():
                shutil.rmtree(copy_root)
            shutil.copytree(REPO_ROOT / "src", copy_root)
            apply_mutation(copy_root, name)
            results[name] = run_probe(kind, copy_root)
            results[name]["mutation"] = name
        if copy_root.exists():
            shutil.rmtree(copy_root)
        shutil.copytree(REPO_ROOT / "src", copy_root)
        apply_mutation(copy_root, "routing")
        apply_mutation(copy_root, "invariants")
        results["combined_routing_and_invariants"] = run_probe("combined", copy_root)
    after = {str(path.relative_to(REPO_ROOT)): sha256(path) for path in watched}
    report = {
        "before_sha256": before,
        "after_sha256": after,
        "working_tree_unchanged": before == after,
        "results": results,
    }
    args.evidence.parent.mkdir(parents=True, exist_ok=True)
    args.evidence.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"working_tree_unchanged": before == after, "evidence": str(args.evidence)}
        )
    )
    return 0 if before == after and results["control"]["exit_code"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
