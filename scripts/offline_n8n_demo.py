"""Offline demonstration of the AWRE + n8n integration (Day 003 Task 003).

Everything here is SIMULATED and OFFLINE. No live provider is called, no ``.env`` file is read, no
API key is needed, nothing leaves this machine, and nothing is approved, paid or sent. The "AI
extraction" is the closed ``offline-demo-simulated`` catalog of five synthetic documents.

What actually runs
------------------
* a REAL AWRE API process (``python -m awre.api``, offline mode) on 127.0.0.1:8000 with a temporary
  SQLite database that is deleted at the end;
* a REAL, pinned, isolated n8n process (installed by ``scripts/install_local_n8n.ps1``) executing the
  exported workflow ``integrations/n8n/workflows/awre-document-processing.json`` through its
  production webhook ``POST /webhook/awre-submit``;
* ten scenarios sent to that webhook. After each one, registry / workflow / review counts are read
  with an independent read-only SQLite connection and compared with literals written down below
  (expected values come from the documented AWRE semantics, not from the code under test).

Every process this script starts is stopped before it exits.

Windows (PowerShell), from the repository root::

    .\\.venv\\Scripts\\python.exe scripts\\offline_n8n_demo.py

Exit code 0 only if every check passed. Sanitized evidence (no paths, no secrets) is written to
``--evidence`` when given.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "integrations" / "n8n"))
try:
    import httpx
    import stack  # integrations/n8n/stack.py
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
CONFLICT = SAMPLES / "invoices" / "conflicting-amount-invoice-001.txt"
MISREAD = SAMPLES / "invoices" / "api-demo-misread-total-001.txt"

BANNER = "SIMULATED OFFLINE DEMO - no live API, no .env, no key, no payment, no approval, no notification"


class Report:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[str] = []

    def check(self, label: str, actual: Any, expected: Any) -> None:
        if actual == expected:
            self.passed += 1
            print(f"      ok    {label}: {actual!r}")
        else:
            self.failed.append(label)
            print(f"      FAIL  {label}: expected {expected!r}, got {actual!r}")


# ------------------------------------------------------------ independent database reads


def read_db(path: Path, sql: str) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in connection.execute(sql)]
    finally:
        connection.close()


def counts(db: Path) -> tuple[int, int, int]:
    """(registered invoices, workflow executions, review items)."""

    (reg,), (wf,), (rev,) = (
        read_db(db, "SELECT COUNT(*) FROM invoice_records")[0],
        read_db(db, "SELECT COUNT(*) FROM workflow_executions")[0],
        read_db(db, "SELECT COUNT(*) FROM review_items")[0],
    )
    return int(reg), int(wf), int(rev)


# --------------------------------------------------------------------------- scenarios


class Scenario:
    def __init__(
        self,
        number: int,
        title: str,
        key: str,
        invoice: Path,
        *,
        expect_http: int,
        expect_outcome: str | None,
        expect_branch: str,
        expect_delta: tuple[int, int, int],
        expect_review: bool,
        expect_retry: bool = False,
        note: str = "",
    ) -> None:
        self.number, self.title, self.key, self.invoice = number, title, key, invoice
        self.expect_http, self.expect_outcome, self.expect_branch = (
            expect_http,
            expect_outcome,
            expect_branch,
        )
        self.expect_delta, self.expect_review, self.expect_retry, self.note = (
            expect_delta,
            expect_review,
            expect_retry,
            note,
        )


SCENARIOS = [
    Scenario(
        1,
        "Valid contract and invoice",
        "demo-001",
        MATCHING,
        expect_http=200,
        expect_outcome="READY_FOR_HUMAN_REVIEW",
        expect_branch="HUMAN_REVIEW",
        expect_delta=(1, 1, 1),
        expect_review=True,
    ),
    Scenario(
        2,
        "Business exception (invoice total above the contract)",
        "demo-002",
        OVERBILLED,
        expect_http=200,
        expect_outcome="BUSINESS_EXCEPTION",
        expect_branch="BUSINESS_EXCEPTION",
        expect_delta=(1, 1, 1),
        expect_review=True,
        note="HTTP 200 from AWRE, but n8n must NOT take the normal branch.",
    ),
    Scenario(
        3,
        "Incorrect simulated extraction (misread total)",
        "demo-003",
        MISREAD,
        expect_http=200,
        expect_outcome="SOURCE_VERIFICATION_REQUIRED",
        expect_branch="SOURCE_VERIFICATION",
        expect_delta=(0, 1, 1),
        expect_review=True,
        note="The simulated extractor misread the total; AWRE could not verify it against the source text, so nothing is registered.",
    ),
    Scenario(
        4,
        "Exact duplicate under a new key",
        "demo-004",
        MATCHING,
        expect_http=200,
        expect_outcome="DUPLICATE_BLOCKED",
        expect_branch="DUPLICATE_STOP",
        expect_delta=(0, 1, 0),
        expect_review=False,
    ),
    Scenario(
        5,
        "Conflicting duplicate (same invoice number, different total)",
        "demo-005",
        CONFLICT,
        expect_http=200,
        expect_outcome="DUPLICATE_CONFLICT",
        expect_branch="DUPLICATE_CONFLICT",
        expect_delta=(0, 1, 1),
        expect_review=True,
    ),
    Scenario(
        6,
        "Idempotent replay (key demo-001 again, same bytes)",
        "demo-001",
        MATCHING,
        expect_http=200,
        expect_outcome="IDEMPOTENT_REPLAY",
        expect_branch="REPLAY",
        expect_delta=(0, 0, 0),
        expect_review=True,
        note="A stored result, not new output; it references the original execution and review item.",
    ),
    Scenario(
        7,
        "Changed request under the same key (key demo-001, different invoice)",
        "demo-001",
        OVERBILLED,
        expect_http=409,
        expect_outcome="IDEMPOTENCY_CONFLICT",
        expect_branch="REQUEST_CONFLICT",
        expect_delta=(0, 0, 0),
        expect_review=False,
    ),
]


def post(url: str, key: str, invoice: Path) -> httpx.Response:
    files = {
        "contract": ("contract.txt", CONTRACT.read_bytes(), "text/plain"),
        "invoice": ("invoice.txt", invoice.read_bytes(), "text/plain"),
    }
    return httpx.post(url, files=files, headers={"Idempotency-Key": key}, timeout=90)


def run_scenario(
    report: Report,
    evidence: list[dict[str, Any]],
    scenario: Scenario,
    webhook: str,
    db: Path,
    state: dict[str, Any],
    *,
    total: int = 10,
) -> dict[str, Any]:
    print(f"\n[{scenario.number}/{total}] {scenario.title}   [SIMULATED]")
    before = counts(db)
    response = post(webhook, scenario.key, scenario.invoice)
    return conclude(report, evidence, scenario, response, db, before, state, total)


def conclude(
    report: Report,
    evidence: list[dict[str, Any]],
    scenario: Scenario,
    response: httpx.Response,
    db: Path,
    before: tuple[int, int, int],
    state: dict[str, Any],
    total: int,
) -> dict[str, Any]:
    body = response.json()
    after = counts(db)
    delta = tuple(a - b for a, b in zip(after, before, strict=True))
    awre = body.get("awre") or {}
    review = awre.get("review_item_id")
    retry = body.get("retry")
    print(f"      request id         : {body.get('request_id')} (n8n execution)")
    print(f"      Idempotency-Key    : {scenario.key}")
    print(f"      n8n response HTTP  : {response.status_code}")
    print(f"      backend HTTP       : {awre.get('http_status')}")
    print(f"      AWRE outcome       : {awre.get('outcome') or awre.get('error_code')}")
    print(
        f"      n8n branch         : {body.get('branch')} -> {body.get('automation_status')}"
    )
    print(f"      result origin      : {body.get('result_origin')}")
    print(f"      review reference   : {review}")
    print(
        f"      registry/workflows/reviews: {after[0]} / {after[1]} / {after[2]}   (change {delta[0]:+d} / {delta[1]:+d} / {delta[2]:+d})"
    )
    print(f"      retry guidance     : {retry['instruction'] if retry else 'none'}")
    if scenario.note:
        print(f"      note               : {scenario.note}")
    report.check("n8n HTTP status", response.status_code, scenario.expect_http)
    report.check("AWRE outcome", awre.get("outcome"), scenario.expect_outcome)
    report.check("n8n branch", body.get("branch"), scenario.expect_branch)
    report.check(
        "database change (registry, workflows, reviews)", delta, scenario.expect_delta
    )
    report.check("review reference present", review is not None, scenario.expect_review)
    report.check("retry guidance present", retry is not None, scenario.expect_retry)
    report.check(
        "approval and payment flags",
        (body["safety"]["financial_approval"], body["safety"]["payment_action"]),
        (False, False),
    )
    state[scenario.number] = body
    evidence.append(
        {
            "scenario": scenario.number,
            "title": scenario.title,
            "simulated": True,
            "idempotency_key": scenario.key,
            "n8n_request_id": body.get("request_id"),
            "n8n_http_status": response.status_code,
            "backend_http_status": awre.get("http_status"),
            "awre_outcome": awre.get("outcome"),
            "awre_error_code": awre.get("error_code"),
            "n8n_branch": body.get("branch"),
            "automation_status": body.get("automation_status"),
            "result_origin": body.get("result_origin"),
            "review_item_id": review,
            "database_counts_after": {
                "registry": after[0],
                "workflows": after[1],
                "reviews": after[2],
            },
            "database_change": {
                "registry": delta[0],
                "workflows": delta[1],
                "reviews": delta[2],
            },
            "retry": retry,
        }
    )
    return body


# --------------------------------------------------------------------------------- main


def n8n_executions(runtime: Path) -> list[dict[str, Any]]:
    database = runtime / ".n8n" / "database.sqlite"
    rows = read_db(
        database,
        "SELECT id, status, mode FROM execution_entity ORDER BY CAST(id AS INTEGER)",
    )
    return [{"id": str(row[0]), "status": row[1], "mode": row[2]} for row in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--n8n-port", type=int, default=stack.DEFAULT_N8N_PORT)
    parser.add_argument("--evidence", help="write sanitized JSON evidence to this file")
    args = parser.parse_args(argv)

    print(BANNER)
    report = Report()
    evidence: list[dict[str, Any]] = []
    state: dict[str, Any] = {}
    demo_root = REPO_ROOT / "runtime" / "n8n" / "demo-state"
    if demo_root.exists():
        shutil.rmtree(demo_root)
    workdir = Path(tempfile.mkdtemp(prefix="awre-n8n-demo-"))
    db = workdir / "demo.db"
    config = stack.StackConfig(
        n8n_port=args.n8n_port, state_root=demo_root, awre_database=db
    )
    started: list[str] = []
    try:
        versions = stack.check_prerequisites(config)
        print(
            f"Node.js {versions['node']}, npm {versions['npm']}, n8n {versions['n8n']} (isolated under runtime/n8n)"
        )
        stack.start_awre(config)
        started.append("awre")
        print(
            f"AWRE started (offline, SIMULATED): {config.awre_url}   temporary database, deleted at the end"
        )
        stack.start_n8n(config)
        started.append("n8n")
        print(f"n8n started: webhook {config.webhook_url}")
        n8n_pid = stack.recorded_pid(config, "n8n")
        assert n8n_pid is not None
        # n8n: every listening socket of the process we started. AWRE: every listener on its port (the
        # recorded pid is the virtual-environment launcher; the server itself is its child process).
        n8n_sockets, awre_sockets = (
            stack.listening_addresses(n8n_pid),
            stack.listening_on_port(config.awre_port),
        )
        print(f"listening sockets: n8n {n8n_sockets}, AWRE {awre_sockets}")
        report.check(
            "n8n listens on loopback only",
            all(a.startswith("127.0.0.1:") for a in n8n_sockets) and bool(n8n_sockets),
            True,
        )
        report.check(
            "AWRE listens on loopback only",
            all(a.startswith("127.0.0.1:") for a in awre_sockets)
            and bool(awre_sockets),
            True,
        )
        total = 10

        for scenario in SCENARIOS:
            run_scenario(
                report, evidence, scenario, config.webhook_url, db, state, total=total
            )

        # 8. backend unavailable (controlled failure: the AWRE process is stopped)
        eight = Scenario(
            8,
            "Backend unavailable (AWRE stopped on purpose)",
            "demo-008",
            MISREAD,
            expect_http=503,
            expect_outcome=None,
            expect_branch="SAFE_RETRY",
            expect_delta=(0, 0, 0),
            expect_review=False,
            expect_retry=True,
            note="Nothing may be reported as a result. The caller is told to repeat the identical request.",
        )
        print(f"\n[8/{total}] {eight.title}   [SIMULATED]")
        stack.stop_awre(config)
        started.remove("awre")
        before = counts(db)
        failed = post(config.webhook_url, eight.key, eight.invoice)
        failed_body = conclude(
            report, evidence, eight, failed, db, before, state, total
        )
        report.check(
            "backend error code",
            failed_body["awre"]["error_code"],
            "BACKEND_UNAVAILABLE",
        )
        report.check(
            "no new key is allowed", failed_body["retry"]["new_key_allowed"], False
        )

        # 9. safe retry with the same key and the same bytes
        nine = Scenario(
            9,
            "Safe retry (same key, same bytes) after AWRE is back",
            "demo-008",
            MISREAD,
            expect_http=200,
            expect_outcome="SOURCE_VERIFICATION_REQUIRED",
            expect_branch="SOURCE_VERIFICATION",
            expect_delta=(0, 1, 1),
            expect_review=True,
            note="Exactly one workflow row is stored for this key.",
        )
        print(f"\n[9/{total}] {nine.title}   [SIMULATED]")
        stack.start_awre(config)
        started.append("awre")
        before = counts(db)
        retry = post(config.webhook_url, nine.key, nine.invoice)
        conclude(report, evidence, nine, retry, db, before, state, total)
        report.check(
            "rows stored under the retried key",
            read_db(
                db,
                "SELECT COUNT(*) FROM workflow_executions WHERE idempotency_key = 'demo-008'",
            ),
            [(1,)],
        )

        # 10. persistent history and review items (a second AWRE restart; history read through the API)
        print(f"\n[10/{total}] Persistent history and review items   [SIMULATED]")
        stack.stop_awre(config)
        started.remove("awre")
        stack.start_awre(config)
        started.append("awre")
        sql_totals = counts(db)
        listing = httpx.get(
            f"{config.awre_url}/api/v1/workflows?limit=100", timeout=30
        ).json()
        reviews = httpx.get(
            f"{config.awre_url}/api/v1/reviews?limit=100", timeout=30
        ).json()
        outcomes = sorted(item["outcome"] for item in listing["data"])
        states = sorted({item["review"]["state"] for item in reviews["data"]})
        decisions = read_db(db, "SELECT COUNT(*) FROM review_decisions")[0][0]
        print(
            f"      registry/workflows/reviews (SQL)   : {sql_totals[0]} / {sql_totals[1]} / {sql_totals[2]}"
        )
        print(
            f"      workflows listed by the API        : {listing['page']['total']}   outcomes {outcomes}"
        )
        print(
            f"      review items listed by the API     : {reviews['page']['total']}   states {states}"
        )
        print(f"      review decisions (nothing closed)  : {decisions}")
        report.check(
            "registry, workflows, reviews after restart (SQL)", sql_totals, (2, 6, 5)
        )
        report.check(
            "workflows listed by the API after restart", listing["page"]["total"], 6
        )
        report.check(
            "review items listed by the API after restart", reviews["page"]["total"], 5
        )
        report.check(
            "stored outcomes",
            outcomes,
            sorted(
                [
                    "READY_FOR_HUMAN_REVIEW",
                    "BUSINESS_EXCEPTION",
                    "SOURCE_VERIFICATION_REQUIRED",
                    "DUPLICATE_BLOCKED",
                    "DUPLICATE_CONFLICT",
                    "SOURCE_VERIFICATION_REQUIRED",
                ]
            ),
        )
        report.check("every review item is still OPEN", states, ["OPEN"])
        report.check("no review decision was made by the automation", decisions, 0)
        report.check(
            "replay referenced the first review item",
            state[6]["awre"]["review_item_id"],
            state[1]["awre"]["review_item_id"],
        )
        report.check(
            "replay referenced the original execution",
            state[6]["awre"]["original_workflow_execution_id"],
            state[1]["awre"]["workflow_execution_id"],
        )
        evidence.append(
            {
                "scenario": 10,
                "title": "Persistent history and review items",
                "simulated": True,
                "database_counts": {
                    "registry": sql_totals[0],
                    "workflows": sql_totals[1],
                    "reviews": sql_totals[2],
                },
                "api_listed": {
                    "workflows": listing["page"]["total"],
                    "reviews": reviews["page"]["total"],
                },
                "stored_outcomes": outcomes,
                "review_states": states,
                "review_decisions": decisions,
            }
        )

        runs = n8n_executions(config.n8n_data_dir)
        print(
            f"\nn8n execution records (read from n8n's own database): {len(runs)}   statuses {sorted({r['status'] for r in runs})}"
        )
        report.check(
            "n8n executions that finished successfully",
            sum(1 for r in runs if r["status"] == "success"),
            9,
        )
        report.check(
            "n8n executions in error", sum(1 for r in runs if r["status"] == "error"), 0
        )
        evidence.append({"n8n_executions": runs, "versions": versions})
    finally:
        stack.stop_all(config)
        started.clear()
        leftovers = [port for port in (8000, args.n8n_port) if stack.port_in_use(port)]
        shutil.rmtree(workdir, ignore_errors=True)
        print("\nStopped every process this demo started; temporary database removed.")
        if leftovers:
            report.failed.append(f"ports still open: {leftovers}")
            print(f"WARNING: ports still open: {leftovers}")

    if args.evidence:
        path = Path(args.evidence)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "banner": BANNER,
                    "checks_passed": report.passed,
                    "checks_failed": report.failed,
                    "evidence": evidence,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"Sanitized evidence written to {path}")
    print(f"\nChecks passed: {report.passed}   failed: {len(report.failed)}")
    if report.failed:
        print("FAILED: " + "; ".join(report.failed))
        return 1
    print(
        "RESULT: all checks passed (SIMULATED data, loopback only, nothing approved or paid)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
