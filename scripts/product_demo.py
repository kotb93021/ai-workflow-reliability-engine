"""Isolated product demonstration for AWRE (Day 005 Task 002).

Everything here is SIMULATED and OFFLINE. No live provider is called, no ``.env`` file is read,
no API key is needed, and nothing is sent outside this machine. Extraction is the closed
``offline-demo-simulated`` catalog. The demo starts the real application against a separate
database under ``runtime/n8n/product-demo``. It does not open the owner's stack database, the
default API database, or the owner's n8n data directory.

The demo leaves its services running so the dashboard and webhook can be inspected. Stop them
with ``--stop``. ``--reset`` stops only this demo and deletes only the owned demonstration
directory.

Windows (PowerShell), from the repository root::

    .\\.venv\\Scripts\\python.exe scripts\\product_demo.py
    .\\.venv\\Scripts\\python.exe scripts\\product_demo.py --awre-only
    .\\.venv\\Scripts\\python.exe scripts\\product_demo.py --stop
    .\\.venv\\Scripts\\python.exe scripts\\product_demo.py --reset
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "integrations" / "n8n"))
try:
    import httpx
    import stack
except ImportError as error:  # pragma: no cover - environment problem, reported plainly
    print(
        f'Missing dependency ({error.name}). Install with: pip install -e ".[api,dev]"',
        file=sys.stderr,
    )
    raise SystemExit(2) from error

SAMPLES = REPO_ROOT / "samples"
CONTRACT = SAMPLES / "contracts" / "valid-contract-001.txt"
MATCHING = SAMPLES / "invoices" / "matching-invoice-001.txt"
OVERBILLED = SAMPLES / "invoices" / "amount-discrepancy-invoice-001.txt"
MISREAD = SAMPLES / "invoices" / "api-demo-misread-total-001.txt"
CONFLICT = SAMPLES / "invoices" / "conflicting-amount-invoice-001.txt"

DEMO_AWRE_PORT = 8010
DEMO_N8N_PORT = 5688
DEMO_ROOT = REPO_ROOT / "runtime" / "n8n" / "product-demo"
DEMO_DATABASE = DEMO_ROOT / "awre-demo.db"
OWNER_STACK = REPO_ROOT / "runtime" / "n8n" / "stack"
OWNER_STACK_DB = OWNER_STACK / "awre-stack.db"
OWNER_API_DB = REPO_ROOT / "runtime" / "awre-api.db"

BANNER = "SIMULATED OFFLINE PRODUCT DEMO - no live API, no .env, no key, no payment, no approval"

# Independent literals taken from the synthetic source documents, not from the application.
CONTRACT_TOTAL = Decimal("1250.00")
OVERBILLED_TOTAL = Decimal("1400.00")
EXPECTED_DISCREPANCY = OVERBILLED_TOTAL - CONTRACT_TOTAL  # 150.00


class DemoError(RuntimeError):
    """A condition the operator must resolve. Messages never contain secrets."""


@dataclass(frozen=True)
class DemoPaths:
    root: Path
    database: Path
    owner_stack: Path
    owner_stack_db: Path
    owner_api_db: Path


def default_paths() -> DemoPaths:
    return DemoPaths(
        root=DEMO_ROOT,
        database=DEMO_DATABASE,
        owner_stack=OWNER_STACK,
        owner_stack_db=OWNER_STACK_DB,
        owner_api_db=OWNER_API_DB,
    )


def owned_demo_root(paths: DemoPaths) -> Path:
    root = paths.root.resolve()
    if root == paths.owner_stack.resolve():
        raise DemoError(
            "refusing to treat the owner n8n directory as the demo environment"
        )
    if paths.database.resolve() in {
        paths.owner_stack_db.resolve(),
        paths.owner_api_db.resolve(),
    }:
        raise DemoError("the demonstration database must not be an owner database")
    if root.name != "product-demo":
        raise DemoError("the demonstration directory must be named product-demo")
    return root


def demo_config(
    paths: DemoPaths, *, awre_port: int, n8n_port: int
) -> stack.StackConfig:
    owned_demo_root(paths)
    if paths.database.resolve() in {
        paths.owner_stack_db.resolve(),
        paths.owner_api_db.resolve(),
    }:
        raise DemoError("the demonstration database must not be an owner database")
    return stack.StackConfig(
        awre_port=awre_port,
        n8n_port=n8n_port,
        awre_database=paths.database,
        state_root=paths.root,
    )


def owner_database_counts(path: Path) -> dict[str, Any]:
    """Read owner counts through a separate read-only connection. Never writes."""

    if not path.is_file():
        return {"exists": False}
    try:
        registry, workflows, reviews, decisions = counts(path)
    except sqlite3.Error as error:
        return {"exists": True, "readable": False, "error": type(error).__name__}
    return {
        "exists": True,
        "readable": True,
        "registry": registry,
        "workflows": workflows,
        "reviews": reviews,
        "decisions": decisions,
    }


def owner_snapshot(paths: DemoPaths) -> dict[str, Any]:
    return {
        "stack_dir_exists": paths.owner_stack.exists(),
        "stack_db": owner_database_counts(paths.owner_stack_db),
        "api_db": owner_database_counts(paths.owner_api_db),
    }


def assert_owner_unchanged(before: dict[str, Any], after: dict[str, Any]) -> None:
    if before != after:
        raise DemoError("the demonstration changed an owner database fingerprint")


def read_db(path: Path, sql: str) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in connection.execute(sql)]
    finally:
        connection.close()


def integrity(path: Path) -> tuple[str, list[tuple[Any, ...]]]:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        check = str(connection.execute("PRAGMA integrity_check").fetchone()[0])
        foreign = [tuple(row) for row in connection.execute("PRAGMA foreign_key_check")]
        return check, foreign
    finally:
        connection.close()


def counts(path: Path) -> tuple[int, int, int, int]:
    (registry,), (workflows,), (reviews,), (decisions,) = (
        read_db(path, "SELECT COUNT(*) FROM invoice_records")[0],
        read_db(path, "SELECT COUNT(*) FROM workflow_executions")[0],
        read_db(path, "SELECT COUNT(*) FROM review_items")[0],
        read_db(path, "SELECT COUNT(*) FROM review_decisions")[0],
    )
    return int(registry), int(workflows), int(reviews), int(decisions)


def labeled_amount(path: Path, label: str) -> Decimal:
    prefix = f"{label}:"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(prefix):
            return Decimal(line.split(":", 1)[1].strip())
    raise DemoError(f"no {label} line in {path.name}")


def submit(url: str, key: str, invoice: Path, *, timeout: float = 90) -> httpx.Response:
    files = {
        "contract": ("contract.txt", CONTRACT.read_bytes(), "text/plain"),
        "invoice": ("invoice.txt", invoice.read_bytes(), "text/plain"),
    }
    return httpx.post(
        url, files=files, headers={"Idempotency-Key": key}, timeout=timeout
    )


def require_outcome(response: httpx.Response, expected: str) -> dict[str, Any]:
    if response.status_code != 200:
        raise DemoError(
            f"expected HTTP 200 with outcome {expected}, got {response.status_code}"
        )
    body = response.json()
    data = body.get("data") or body
    outcome = data.get("outcome")
    if outcome != expected:
        raise DemoError(f"expected outcome {expected}, got {outcome!r}")
    if (
        data.get("financial_approval") is not False
        or data.get("payment_action") is not False
    ):
        raise DemoError("a demonstration response claimed approval or payment")
    return data


def seed_scenarios(
    config: stack.StackConfig,
    paths: DemoPaths,
    *,
    include_n8n: bool,
) -> dict[str, Any]:
    contract_total = labeled_amount(CONTRACT, "Total Contract Value")
    matching_total = labeled_amount(MATCHING, "Total Amount")
    overbilled_total = labeled_amount(OVERBILLED, "Total Amount")
    if contract_total != CONTRACT_TOTAL or matching_total != CONTRACT_TOTAL:
        raise DemoError(
            "the matching fixture amounts do not match the documented contract value"
        )
    if overbilled_total != OVERBILLED_TOTAL:
        raise DemoError(
            "the overbilling invoice total does not match the documented amount"
        )
    if overbilled_total - contract_total != EXPECTED_DISCREPANCY:
        raise DemoError(
            "the documented discrepancy does not match the source documents"
        )

    api = f"{config.awre_url}/api/v1/workflows"
    results: dict[str, Any] = {}

    matching = require_outcome(
        submit(api, "product-demo-match", MATCHING), "READY_FOR_HUMAN_REVIEW"
    )
    results["A"] = {"outcome": matching["outcome"], "key": "product-demo-match"}

    over = submit(api, "product-demo-over", OVERBILLED)
    over_data = require_outcome(over, "BUSINESS_EXCEPTION")
    detail = httpx.get(
        f"{config.awre_url}/api/v1/workflows/{over_data['workflow_execution_id']}",
        timeout=30,
    ).json()["data"]
    discrepancies = [
        str(rule.get("monetary_discrepancy"))
        for rule in (detail.get("business_report") or {}).get("rule_results") or []
        if rule.get("monetary_discrepancy") is not None
    ]
    if "150.00" not in discrepancies:
        raise DemoError(
            f"expected stored discrepancy 150.00 from the source documents, got {discrepancies!r}"
        )
    results["B"] = {
        "outcome": over_data["outcome"],
        "discrepancy": "150.00",
        "review_item_id": (over_data.get("review") or {}).get("review_item_id"),
        "execution_id": over_data["workflow_execution_id"],
    }

    misread = require_outcome(
        submit(api, "product-demo-misread", MISREAD), "SOURCE_VERIFICATION_REQUIRED"
    )
    results["C"] = {"outcome": misread["outcome"]}

    duplicate = require_outcome(
        submit(api, "product-demo-dup", MATCHING), "DUPLICATE_BLOCKED"
    )
    results["D"] = {"outcome": duplicate["outcome"]}

    before_replay = counts(paths.database)
    replay = require_outcome(
        submit(api, "product-demo-match", MATCHING), "IDEMPOTENT_REPLAY"
    )
    after_replay = counts(paths.database)
    if after_replay != before_replay:
        raise DemoError(
            "same-key replay changed persisted registry, workflow or review counts"
        )
    results["E"] = {"outcome": replay["outcome"], "counts_unchanged": True}

    review_id = results["B"]["review_item_id"]
    if not review_id:
        raise DemoError("the overbilling workflow did not create a review case")
    review = httpx.get(
        f"{config.awre_url}/api/v1/reviews/{review_id}", timeout=30
    ).json()["data"]
    decision = httpx.post(
        f"{config.awre_url}/api/v1/reviews/{review_id}/decision",
        json={
            "disposition": "ACKNOWLEDGE",
            "expected_version": review["review"]["version"],
            "note": "Product demonstration acknowledgement. This is not a financial approval.",
        },
        timeout=30,
    )
    if decision.status_code != 200:
        raise DemoError(f"review decision failed with HTTP {decision.status_code}")
    stored = httpx.get(
        f"{config.awre_url}/api/v1/reviews/{review_id}", timeout=30
    ).json()["data"]
    if not stored.get("decisions"):
        raise DemoError("the review decision was not persisted")
    results["F"] = {
        "review_item_id": review_id,
        "decision_count": len(stored["decisions"]),
        "state": (stored.get("review") or {}).get("state"),
    }

    print("    G  stopping the demo AWRE process to force a backend failure")
    stack.stop_awre(config)
    before_failure = counts(paths.database)
    try:
        failed = submit(api, "product-demo-retry", MATCHING, timeout=5)
        failure_detail = f"HTTP {failed.status_code}"
        if failed.status_code == 200:
            raise DemoError("a stopped backend returned a successful workflow result")
    except httpx.HTTPError as error:
        failure_detail = type(error).__name__
    if counts(paths.database) != before_failure:
        raise DemoError("the backend failure changed persisted counts")
    stack.start_awre(config)
    recovered = require_outcome(
        submit(api, "product-demo-retry", MATCHING), "DUPLICATE_BLOCKED"
    )
    stored_retry = read_db(
        paths.database,
        "SELECT COUNT(*) FROM workflow_executions WHERE idempotency_key = 'product-demo-retry'",
    )
    if stored_retry != [(1,)]:
        raise DemoError("the recovered retry did not store exactly one workflow row")
    results["G"] = {
        "failure": failure_detail,
        "retry_guidance": "repeat the identical request with the same Idempotency-Key and the same document bytes",
        "recovered_outcome": recovered["outcome"],
    }

    if include_n8n:
        webhook = submit(config.webhook_url, "product-demo-webhook", CONFLICT)
        if webhook.status_code != 200:
            raise DemoError(f"the isolated webhook returned HTTP {webhook.status_code}")
        body = webhook.json()
        awre = body.get("awre") or {}
        if awre.get("outcome") != "DUPLICATE_CONFLICT":
            raise DemoError(
                f"expected webhook outcome DUPLICATE_CONFLICT, got {awre.get('outcome')!r}"
            )
        listing = httpx.get(
            f"{config.awre_url}/api/v1/workflows?limit=100", timeout=30
        ).json()["data"]
        keys = {item.get("idempotency_key") for item in listing}
        if "product-demo-webhook" not in keys:
            raise DemoError(
                "the webhook-created workflow is not visible through the API"
            )
        results["webhook"] = {
            "outcome": awre.get("outcome"),
            "branch": body.get("branch"),
            "visible_in_api": True,
        }

    check, foreign = integrity(paths.database)
    if check != "ok" or foreign:
        raise DemoError(f"SQLite integrity failed: {check}, foreign keys {foreign!r}")
    results["sqlite"] = {
        "counts": {
            "registry": counts(paths.database)[0],
            "workflows": counts(paths.database)[1],
            "reviews": counts(paths.database)[2],
            "decisions": counts(paths.database)[3],
        },
        "integrity_check": check,
        "foreign_key_check": foreign,
    }
    return results


def reset_demo(paths: DemoPaths, config: stack.StackConfig) -> None:
    root = owned_demo_root(paths)
    if root.resolve() == paths.owner_stack.resolve():
        raise DemoError(
            "reset refused: the owner stack directory is not a demo directory"
        )
    stack.stop_all(config)
    if root.exists():
        import shutil

        shutil.rmtree(root)
    if (
        paths.owner_stack_db.exists()
        and paths.owner_stack_db.resolve() == paths.database.resolve()
    ):
        raise DemoError(
            "reset refused: the demonstration database resolved to the owner database"
        )


def print_urls(config: stack.StackConfig, *, awre_only: bool) -> None:
    print(f"Dashboard : {config.awre_url}/dashboard")
    print(f"Swagger   : {config.awre_url}/docs")
    print(f"Health    : {config.awre_url}/health")
    if awre_only:
        print("n8n       : not started. Dashboard submissions call FastAPI directly.")
    else:
        print(f"n8n editor: {config.n8n_url}")
        print(f"Webhook   : POST {config.webhook_url}")
        print(
            "Paths     : dashboard -> FastAPI -> AWRE -> SQLite; "
            "external caller -> n8n -> FastAPI -> AWRE -> SQLite"
        )
    print("Extraction is SIMULATED. This is not a live Gemini run.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--awre-port", type=int, default=DEMO_AWRE_PORT)
    parser.add_argument("--n8n-port", type=int, default=DEMO_N8N_PORT)
    parser.add_argument("--awre-only", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--no-seed", action="store_true")
    args = parser.parse_args(argv)

    print(BANNER)
    paths = default_paths()
    try:
        config = demo_config(paths, awre_port=args.awre_port, n8n_port=args.n8n_port)
        if args.status:
            print(json.dumps(stack.status(config), indent=2))
            return 0
        if args.reset:
            before = owner_snapshot(paths)
            reset_demo(paths, config)
            assert_owner_unchanged(before, owner_snapshot(paths))
            print(
                "Reset the isolated demonstration environment only. Owner data was not deleted."
            )
            return 0
        if args.stop:
            stack.stop_all(config)
            print("Stopped the isolated demonstration processes recorded by this demo.")
            return 0

        before = owner_snapshot(paths)
        if args.awre_only:
            stack.check_api_prerequisites()
        else:
            stack.check_prerequisites(config)
        with stack._StackLock(config):
            stack.start_services(config, awre_only=args.awre_only)
        print_urls(config, awre_only=args.awre_only)

        if not args.no_seed:
            existing = 0
            if paths.database.is_file():
                existing = counts(paths.database)[1]
            if existing:
                print(
                    f"The demonstration database already holds {existing} stored workflows. "
                    "Skipping seed. Use --reset for a reproducible empty start."
                )
            else:
                print(
                    "Seeding guided scenarios through the real application interfaces."
                )
                results = seed_scenarios(config, paths, include_n8n=not args.awre_only)
                print(json.dumps(results, indent=2))
        assert_owner_unchanged(before, owner_snapshot(paths))
        print("Owner database fingerprints are unchanged.")
        print(
            "Leave this demo running for inspection. Stop it with: python scripts/product_demo.py --stop"
        )
    except (DemoError, stack.StackError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
