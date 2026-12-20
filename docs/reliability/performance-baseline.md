# Performance baseline

Date: 2026-12-20. These measurements describe one Windows host and the labeled offline demo provider. They are not live Gemini latency and not a production throughput target.

## Method

Command:

```powershell
.\.venv\Scripts\python.exe scripts\benchmark_workflows.py --warmup 3 --samples 25 --output docs\verification\evidence\day-004-benchmark.json
```

Observed exit code: 0. Reported `error_count`: 0.

- Clock: `time.perf_counter`
- Percentile method: nearest-rank
- Warm-up: 3
- Samples: 25
- Database: temporary SQLite file
- Documents: bundled synthetic contract and invoices
- Provider: `offline-demo-simulated`
- API scenario: in-process ASGI `TestClient`, not a public listener
- Concurrent scenario: 4 workers, same idempotency key

Each measured scenario checked the expected routing outcome or HTTP result. Timing is not a unit-test assertion.

## Environment

| Item | Observed |
| --- | --- |
| Platform | `Windows-11-10.0.26300-SP0` |
| Processor | `Intel64 Family 6 Model 158 Stepping 10, GenuineIntel` |
| Python | 3.12.10 |
| SQLite | 3.49.1 |

## Results

Latencies are milliseconds.

| Scenario | Median | P95 | Min | Max | Errors | Provider calls | Persisted workflows / invoices / reviews |
| --- | --- | --- | --- | --- | --- | --- | --- |
| New workflow processing | 14.137 | 15.901 | 12.509 | 17.197 | 0 | 50 | 1 / 1 / 1 |
| Durable idempotent replay | 3.030 | 4.241 | 2.838 | 4.433 | 0 | 0 | 1 / 1 / 1 |
| Business exception routing | 13.439 | 14.467 | 12.867 | 14.562 | 0 | 50 | 1 / 1 / 1 |
| Duplicate classification | 9.843 | 11.305 | 8.910 | 11.612 | 0 | 50 | 2 / 1 / 1 |
| Concurrent identical submissions | 69.327 | 88.324 | 40.900 | 89.207 | 0 | 176 | 1 / 1 / 1 |
| API read and metrics | 14.100 | 17.554 | 12.869 | 34.121 | 0 | 0 | 1 / 1 / 1 |

Provider-call counts are totals across the 25 measured samples. Replay made no provider call. Concurrent identical submissions may repeat provider calls before one transaction commits; the persisted counts still showed one workflow, one invoice and one review item.

Document ingestion, verification and transaction finalization were not timed as separate stages in this baseline. The recorded times are end-to-end scenario times.

## Limitations

- One machine, one process family, synthetic documents.
- Simulated extraction is not a model.
- The API measurement does not include a network hop.
- No production throughput target is claimed.
- Results will vary with hardware and load.
