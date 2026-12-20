#!/usr/bin/env python3
"""Offline workflow performance benchmark (REQ-077).

Uses synthetic sample documents and the labeled offline demo provider. The
database is a temporary SQLite file. Latencies are measured with
``time.perf_counter``. These numbers describe this machine and this simulated
provider. They are not live Gemini latency and not a production throughput target.

Usage:
    python scripts/benchmark_workflows.py --output docs/verification/evidence/day-004-benchmark.json
"""

from __future__ import annotations

import argparse
import json
import math
import platform
import sqlite3
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from awre.api.app import create_app
from awre.api.dependencies import default_workflow_service
from awre.api.settings import ApiSettings
from awre.extraction.provider import ProviderRequest, ProviderResponse
from awre.extraction.providers.offline_demo import OfflineDemoProvider
from awre.persistence import open_stores

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTRACT = REPO_ROOT / "samples" / "contracts" / "valid-contract-001.txt"
MATCHING = REPO_ROOT / "samples" / "invoices" / "matching-invoice-001.txt"
OVERBILLED = REPO_ROOT / "samples" / "invoices" / "amount-discrepancy-invoice-001.txt"

DEFAULT_WARMUP = 3
DEFAULT_SAMPLES = 25
PERCENTILE_METHOD = "nearest-rank"


class CountingProvider:
    """Counts generate() calls. The inner provider remains the labeled offline simulation."""

    def __init__(self, inner: OfflineDemoProvider) -> None:
        self.inner = inner
        self.name = inner.name
        self.mode = inner.mode
        self.model = inner.model
        self.calls = 0
        self._lock = threading.Lock()

    def generate(self, request: ProviderRequest) -> ProviderResponse:
        with self._lock:
            self.calls += 1
        return self.inner.generate(request)


def nearest_rank_percentile(samples: Sequence[float], percentile: float) -> float:
    """Nearest-rank percentile. ``percentile`` is in (0, 100]."""

    if not samples:
        raise ValueError("percentile of an empty sample set")
    if percentile <= 0 or percentile > 100:
        raise ValueError("percentile must be in (0, 100]")
    ordered = sorted(samples)
    rank = math.ceil((percentile / 100.0) * len(ordered))
    return ordered[rank - 1]


def summarize(samples: Sequence[float], *, errors: int) -> dict[str, float | int]:
    if not samples:
        raise ValueError("cannot summarize an empty sample set")
    return {
        "sample_count": len(samples),
        "median_ms": statistics.median(samples),
        "p95_ms": nearest_rank_percentile(samples, 95),
        "min_ms": min(samples),
        "max_ms": max(samples),
        "error_count": errors,
    }


def _counts(path: Path) -> dict[str, int]:
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return {
            "workflow_executions": int(
                connection.execute(
                    "SELECT COUNT(*) FROM workflow_executions"
                ).fetchone()[0]
            ),
            "invoice_records": int(
                connection.execute("SELECT COUNT(*) FROM invoice_records").fetchone()[0]
            ),
            "review_items": int(
                connection.execute("SELECT COUNT(*) FROM review_items").fetchone()[0]
            ),
        }
    finally:
        connection.close()


def _service(db: Path, provider: CountingProvider):
    stores = open_stores(db)
    return stores, default_workflow_service(stores, provider)


def _time_call(action: Callable[[], Any]) -> tuple[float, Any]:
    started = time.perf_counter()
    result = action()
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return elapsed_ms, result


def _run_workflow_scenario(
    *,
    name: str,
    invoice: Path,
    key_factory: Callable[[int], str],
    expected_outcome: str,
    warmup: int,
    samples: int,
    prepare: Callable[[Any, int], None] | None = None,
    fresh_database: bool = True,
) -> dict[str, Any]:
    latencies: list[float] = []
    errors = 0
    provider_calls = 0
    persisted: dict[str, int] | None = None
    total = warmup + samples
    shared_dir = tempfile.TemporaryDirectory(prefix="awre-bench-")
    shared_db = Path(shared_dir.name) / "shared.db"
    try:
        for index in range(total):
            if fresh_database:
                holder = tempfile.TemporaryDirectory(prefix="awre-bench-")
                db = Path(holder.name) / "awre.db"
            else:
                holder = None
                db = shared_db
            provider = CountingProvider(OfflineDemoProvider())
            stores, service = _service(db, provider)
            try:
                if prepare is not None:
                    prepare(service, index)
                before = provider.calls
                key = key_factory(index)
                elapsed_ms, result = _time_call(
                    lambda invoice=invoice, key=key, service=service: service.run(
                        CONTRACT, invoice, key
                    )
                )
                if result.routing_outcome.value != expected_outcome:
                    errors += 1
                if result.financial_approval or result.payment_action:
                    errors += 1
                if index >= warmup:
                    latencies.append(elapsed_ms)
                    provider_calls += provider.calls - before
                    persisted = _counts(db)
            except Exception:
                errors += 1
            finally:
                stores.close()
                if holder is not None:
                    holder.cleanup()
    finally:
        shared_dir.cleanup()
    summary = (
        summarize(latencies, errors=errors)
        if latencies
        else {
            "sample_count": 0,
            "median_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
            "error_count": errors,
        }
    )
    summary.update(
        {
            "scenario": name,
            "provider_call_count": provider_calls,
            "persisted": persisted,
            "expected_outcome": expected_outcome,
        }
    )
    return summary


def _prepare_registered(service: Any, _index: int) -> None:
    result = service.run(CONTRACT, MATCHING, "seed-register")
    if result.routing_outcome.value != "READY_FOR_HUMAN_REVIEW":
        raise RuntimeError("seed registration did not reach READY_FOR_HUMAN_REVIEW")


def _replay_scenario(*, warmup: int, samples: int) -> dict[str, Any]:
    latencies: list[float] = []
    errors = 0
    provider_calls = 0
    persisted: dict[str, int] | None = None
    with tempfile.TemporaryDirectory(prefix="awre-bench-") as folder:
        db = Path(folder) / "awre.db"
        provider = CountingProvider(OfflineDemoProvider())
        stores, service = _service(db, provider)
        try:
            seed = service.run(CONTRACT, MATCHING, "replay-key")
            if seed.routing_outcome.value != "READY_FOR_HUMAN_REVIEW":
                raise RuntimeError("replay seed did not reach READY_FOR_HUMAN_REVIEW")
            for index in range(warmup + samples):
                before = provider.calls
                elapsed_ms, result = _time_call(
                    lambda: service.run(CONTRACT, MATCHING, "replay-key")
                )
                if (
                    result.routing_outcome.value != "IDEMPOTENT_REPLAY"
                    or result.original_workflow_execution_id
                    != seed.workflow_execution_id
                    or provider.calls != before
                ):
                    errors += 1
                if index >= warmup:
                    latencies.append(elapsed_ms)
                    provider_calls += provider.calls - before
            persisted = _counts(db)
            if persisted["workflow_executions"] != 1:
                errors += 1
        finally:
            stores.close()
    summary = summarize(latencies, errors=errors)
    summary.update(
        {
            "scenario": "durable_idempotent_replay",
            "provider_call_count": provider_calls,
            "persisted": persisted,
            "expected_outcome": "IDEMPOTENT_REPLAY",
        }
    )
    return summary


def _concurrent_scenario(
    *, warmup: int, samples: int, workers: int = 4
) -> dict[str, Any]:
    latencies: list[float] = []
    errors = 0
    provider_calls = 0
    persisted: dict[str, int] | None = None
    for index in range(warmup + samples):
        with tempfile.TemporaryDirectory(prefix="awre-bench-") as folder:
            db = Path(folder) / "awre.db"
            provider = CountingProvider(OfflineDemoProvider())
            stores, service = _service(db, provider)
            stores.close()

            def submit(
                slot: int, db: Path = db, provider: CountingProvider = provider
            ) -> str:
                local_stores, local_service = _service(db, provider)
                try:
                    result = local_service.run(CONTRACT, MATCHING, "same-key")
                    return result.routing_outcome.value
                finally:
                    local_stores.close()

            started = time.perf_counter()
            try:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    outcomes = list(pool.map(submit, range(workers)))
            except Exception:
                outcomes = []
                errors += 1
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            first = outcomes.count("READY_FOR_HUMAN_REVIEW")
            replay = outcomes.count("IDEMPOTENT_REPLAY")
            if first != 1 or replay != workers - 1:
                errors += 1
            counts = _counts(db)
            if counts["workflow_executions"] != 1 or counts["invoice_records"] != 1:
                errors += 1
            if index >= warmup:
                latencies.append(elapsed_ms)
                provider_calls += provider.calls
                persisted = counts
    summary = summarize(latencies, errors=errors)
    summary.update(
        {
            "scenario": "concurrent_identical_submissions",
            "workers": workers,
            "provider_call_count": provider_calls,
            "persisted": persisted,
            "expected_outcome": "one READY_FOR_HUMAN_REVIEW and the rest IDEMPOTENT_REPLAY",
        }
    )
    return summary


def _api_scenario(*, warmup: int, samples: int) -> dict[str, Any]:
    latencies: list[float] = []
    errors = 0
    with tempfile.TemporaryDirectory(prefix="awre-bench-") as folder:
        db = Path(folder) / "awre.db"
        settings = ApiSettings(
            database_path=db, upload_temp_root=Path(folder) / "uploads"
        )
        app = create_app(settings)
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/workflows",
                headers={"Idempotency-Key": "bench-api"},
                files={
                    "contract": ("contract.txt", CONTRACT.read_bytes(), "text/plain"),
                    "invoice": ("invoice.txt", MATCHING.read_bytes(), "text/plain"),
                },
            )
            if created.status_code != 200:
                raise RuntimeError("API seed submission failed")
            execution_id = created.json()["data"]["workflow_execution_id"]
            for index in range(warmup + samples):
                started = time.perf_counter()
                detail = client.get(f"/api/v1/workflows/{execution_id}")
                metrics = client.get("/api/v1/metrics")
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                if (
                    detail.status_code != 200
                    or metrics.status_code != 200
                    or detail.json()["data"]["outcome"] != "READY_FOR_HUMAN_REVIEW"
                    or metrics.json()["data"]["workflow_executions_total"] != 1
                ):
                    errors += 1
                if index >= warmup:
                    latencies.append(elapsed_ms)
            persisted = _counts(db)
    summary = summarize(latencies, errors=errors)
    summary.update(
        {
            "scenario": "api_read_and_metrics",
            "provider_call_count": 0,
            "persisted": persisted,
            "expected_outcome": "READY_FOR_HUMAN_REVIEW",
            "transport": "in-process ASGI TestClient; not a network listener",
        }
    )
    return summary


def run_benchmark(*, warmup: int, samples: int) -> dict[str, Any]:
    scenarios = [
        _run_workflow_scenario(
            name="new_workflow_processing",
            invoice=MATCHING,
            key_factory=lambda index: f"new-{index}",
            expected_outcome="READY_FOR_HUMAN_REVIEW",
            warmup=warmup,
            samples=samples,
        ),
        _replay_scenario(warmup=warmup, samples=samples),
        _run_workflow_scenario(
            name="business_exception_routing",
            invoice=OVERBILLED,
            key_factory=lambda index: f"exc-{index}",
            expected_outcome="BUSINESS_EXCEPTION",
            warmup=warmup,
            samples=samples,
        ),
        _run_workflow_scenario(
            name="duplicate_classification",
            invoice=MATCHING,
            key_factory=lambda index: f"dup-{index}",
            expected_outcome="DUPLICATE_BLOCKED",
            warmup=warmup,
            samples=samples,
            prepare=_prepare_registered,
        ),
        _concurrent_scenario(warmup=warmup, samples=samples),
        _api_scenario(warmup=warmup, samples=samples),
    ]
    connection = sqlite3.connect(":memory:")
    sqlite_version = connection.execute("select sqlite_version()").fetchone()[0]
    connection.close()
    return {
        "label": "SIMULATED offline provider; not live Gemini latency",
        "percentile_method": PERCENTILE_METHOD,
        "clock": "time.perf_counter",
        "warmup_count": warmup,
        "sample_count": samples,
        "environment": {
            "platform": platform.platform(),
            "processor": platform.processor(),
            "python_version": sys.version.split()[0],
            "sqlite_version": sqlite_version,
            "database": "temporary SQLite file, WAL via application defaults",
        },
        "scenarios": scenarios,
        "error_count": sum(int(item["error_count"]) for item in scenarios),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT
        / "docs"
        / "verification"
        / "evidence"
        / "day-004-benchmark.json",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.warmup < 0 or args.samples < 5:
        parser.error("warmup must be >= 0 and samples must be >= 5")
    report = run_benchmark(warmup=args.warmup, samples=args.samples)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps({"error_count": report["error_count"], "output": str(args.output)})
    )
    return 0 if report["error_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
