# ADR-026: Performance measurement policy

- Status: Accepted
- Date: 2026-12-20
- Task: Day 004 Task 002
- Requirements: REQ-077

## Context

Workflow latency depends on the machine, SQLite, and whether extraction is the labeled offline simulation or a live provider. A single timing printed from a demo is not a baseline.

## Decision

Offline benchmarks use synthetic documents, the labeled offline provider, a temporary SQLite database, and a monotonic clock. They record environment, warm-up, sample count, median, nearest-rank P95, minimum, maximum, errors, provider calls and persisted counts. Correctness is checked during the run.

Simulated-provider latency is not reported as live Gemini latency. No production throughput target is invented. Timing is not a unit-test assertion. The harness helpers have deterministic tests.

## Consequences

The repository can reproduce a local baseline. The numbers remain specific to the recorded host and provider mode.
