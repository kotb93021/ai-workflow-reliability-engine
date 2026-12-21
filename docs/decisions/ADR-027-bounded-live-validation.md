# ADR-027: Bounded live validation

- Status: Accepted
- Date: 2026-12-21
- Task: Day 004 Task 003
- Requirements: REQ-082 to REQ-093

## Context

Offline tests and the labeled demo provider do not show that the real n8n webhook, FastAPI, Gemini adapter, verification, business rules, persistence and review path work together. An unbounded live run can spend paid API usage, retry silently, or write into the owner's normal database.

## Decision

Live end-to-end validation is an explicit `--live` experiment. It uses an isolated loopback API, SQLite database and n8n instance. The owner's normal stack, database, account and workflows are not used for the live requests.

The isolated API process is started with `AWRE_API_MODE=gemini`, `AWRE_PROVIDER=gemini`, `AWRE_ENABLE_LIVE_LLM=true` and an explicit model. The key is loaded only by the existing configuration loader from the ignored local `.env`. The key is not passed to n8n, printed, or written into evidence.

The Gemini adapter keeps SDK retry attempts at 1. A process-scoped generation budget wraps the real provider and refuses a fifth generation attempt. A metadata lookup is not counted as generation. There is no mock fallback and no automatic generation retry.

Normal execution defaults remain offline. Pytest and GitHub Actions do not run the live harness.

A safely rejected incorrect extraction is a reliability observation. It is not a passing extraction-accuracy result. Two live workflow samples are not a P95.

## Consequences

The repository can record a small live synthetic experiment. The result does not establish general extraction accuracy, production readiness, financial approval or payment handling.
