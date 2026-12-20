# ADR-025: Engineering quality gates

- Status: Accepted
- Date: 2026-12-20
- Task: Day 004 Task 002
- Requirements: REQ-070, REQ-071, REQ-072, REQ-073, REQ-074, REQ-078, REQ-080, REQ-081

## Context

A large passing test count does not show that lint, types, coverage, dependency advisories or CI were actually run. Day 004 Task 001 recorded static analysis as NOT RUN.

## Decision

Quality tools are pinned in a dedicated `quality` extra, separate from runtime and test extras. Documented commands run Ruff, Mypy, coverage, Bandit and pip-audit.

Mypy checks `src/awre` without claiming strict mode. Coverage is measured for `awre` only. A coverage threshold, if set, is derived from the observed baseline.

CI uses least-privilege GitHub Actions, pinned official action SHAs, and no repository secrets. The default workflow does not run live Gemini or the owner's n8n runtime. Windows-only stack checks stay in the suite and may be skipped on other platforms only with an explicit limitation.

Gate results are reported as PASS, FAIL, NOT RUN or INCOMPLETE. An aborted command is not a PASS.

## Consequences

The prototype gains reproducible local and CI checks. Those checks do not make the unauthenticated local API production-ready, and they do not prove correctness.
