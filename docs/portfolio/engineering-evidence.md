# Engineering evidence index

This index points to existing repository evidence. It does not combine unrelated observations into an accuracy, reliability or quality score. Historical results remain historical until a later check re-executes them.

Day 005 Task 003 release-candidate results, once executed, are recorded in [`docs/verification/day-005-task-003.md`](../verification/day-005-task-003.md) and [`docs/verification/final-quality-gate.md`](../verification/final-quality-gate.md).

## Requirements and traceability

- **What was verified.** Requirements REQ-001 through REQ-135, acceptance identifiers, and a traceability table that distinguishes specified work from implemented coverage.
- **How it was verified.** Requirements were written before implementation. Traceability rows name the tests or verification notes that cover each requirement.
- **Links.** [`docs/requirements/requirements.md`](../requirements/requirements.md)
- **Limitations.** A listed requirement is not by itself runtime evidence.
- **Currency.** Current as of Day 005 Task 003 requirements. Implementation coverage for Task 003 is recorded after release verification.

## Architecture decisions

- **What was verified.** 28 architecture decision records, ADR-001 through ADR-028, covering project structure, provider independence, verification, persistence, API contracts, n8n boundaries, provenance, quality gates, live validation and the dashboard.
- **How it was verified.** Each ADR records the decision, context and consequences for an implemented or explicitly bounded choice.
- **Links.** [`docs/decisions/`](../decisions/)
- **Limitations.** An ADR is a design record, not a production certification.
- **Currency.** Historical records that remain the current design basis.

## Engineering case studies

- **What was verified.** 10 case studies covering wrong AI claims, business discrepancies, duplicate detection, routing, atomic finalization, API contracts, n8n, provenance, measurement and live end-to-end validation.
- **How it was verified.** Each case study cites fixtures, tests or recorded experiment evidence.
- **Links.** [`docs/case-studies/`](../case-studies/)
- **Limitations.** Case studies use synthetic documents.
- **Currency.** Historical engineering records. The portfolio case study in this folder is a release summary of those records.

## Independent source verification

- **What was verified.** Schema-valid claims can still fail if the source quote does not support the field. Verification can return `VERIFIED`, `CONTRADICTED`, `REVIEW_REQUIRED` or `UNVERIFIABLE` within documented layouts.
- **How it was verified.** Independent expected-value fixtures, verification tests VER-001 to VER-027, and the case study of a valid quote supporting the wrong claim.
- **Links.** [`docs/case-studies/valid-evidence-wrong-ai-claim.md`](../case-studies/valid-evidence-wrong-ai-claim.md), [`tests/integration/test_verification.py`](../../tests/integration/test_verification.py), [`docs/decisions/ADR-009-independent-semantic-verification.md`](../decisions/ADR-009-independent-semantic-verification.md)
- **Limitations.** Deterministic verification covers documented labeled synthetic layouts. Unsupported layouts are not certified.
- **Currency.** Historical offline evidence, still covered by the default suite.

## Business validation

- **What was verified.** After independent verification, RULE-001 to RULE-005 compare contract reference, vendor, currency, exact amount and required information. A genuine overbill is `BUSINESS_EXCEPTION`. An AI misread is `SOURCE_VERIFICATION_REQUIRED`.
- **How it was verified.** Business tests, the business-validation demo, and the live overbilling experiment with discrepancy `150.00`.
- **Links.** [`docs/case-studies/ai-error-versus-business-discrepancy.md`](../case-studies/ai-error-versus-business-discrepancy.md), [`docs/verification/day-002-task-001.md`](../verification/day-002-task-001.md), [`docs/verification/day-004-task-003.md`](../verification/day-004-task-003.md)
- **Limitations.** Demonstration policy only. Taxes, installments, partial payments and amendments are not implemented. Passing rules is not approval.
- **Currency.** Offline checks are current with the default suite. The live overbilling observation is historical Day 004 evidence.

## Duplicate detection

- **What was verified.** Exact-file duplicates, business duplicates from verified vendor and invoice ID, and conflicting duplicates that share identity but carry different verified data.
- **How it was verified.** Deduplication tests and the duplicate-detection case study.
- **Links.** [`docs/case-studies/beyond-file-hash-duplicate-detection.md`](../case-studies/beyond-file-hash-duplicate-detection.md), [`docs/verification/day-002-task-002.md`](../verification/day-002-task-002.md), [`docs/decisions/ADR-013-business-identity-and-deduplication.md`](../decisions/ADR-013-business-identity-and-deduplication.md)
- **Limitations.** No fuzzy vendor matching. Duplicate detection does not approve or pay.
- **Currency.** Historical implementation evidence, still covered by the default suite.

## Idempotency

- **What was verified.** A same-key replay returns the stored result without a second registration or review item. Key reuse with a different request is an explicit conflict. Replay does not re-extract.
- **How it was verified.** Workflow and persistence tests; Day 004 live replay left generation attempts at 4; Day 005 product demo observed `IDEMPOTENT_REPLAY`.
- **Links.** [`docs/decisions/ADR-014-idempotency-and-replay-policy.md`](../decisions/ADR-014-idempotency-and-replay-policy.md), [`docs/decisions/ADR-016-workflow-idempotency-and-recovery.md`](../decisions/ADR-016-workflow-idempotency-and-recovery.md), [`docs/case-studies/live-ai-end-to-end-workflow-validation.md`](../case-studies/live-ai-end-to-end-workflow-validation.md)
- **Limitations.** Keys are retained indefinitely. This is local SQLite idempotency, not distributed exactly-once execution. Concurrent identical submissions may repeat provider calls before one transaction commits.
- **Currency.** Offline checks remain in the default suite. The live zero-additional-generation replay is historical.

## Transaction rollback

- **What was verified.** Faults inside finalization roll back registration, deduplication evidence, workflow result, events, review item and provenance together. A failure after commit is reported as an uncertain outcome.
- **How it was verified.** Persistence tests with injected fault points, and the persistence demonstration.
- **Links.** [`docs/case-studies/atomic-workflow-finalization.md`](../case-studies/atomic-workflow-finalization.md), [`docs/verification/day-003-task-001.md`](../verification/day-003-task-001.md), [`docs/decisions/ADR-018-atomic-workflow-finalization.md`](../decisions/ADR-018-atomic-workflow-finalization.md)
- **Limitations.** One process family and one SQLite file. Not a distributed transaction.
- **Currency.** Historical offline evidence, still covered by the default suite.

## Concurrent submissions

- **What was verified.** Concurrent identical submissions persist one workflow, one invoice and one review item. Concurrent provider calls are not prevented.
- **How it was verified.** Persistence concurrency tests and the offline performance baseline concurrent scenario.
- **Links.** [`tests/integration/test_persistence_concurrency.py`](../../tests/integration/test_persistence_concurrency.py), [`docs/reliability/performance-baseline.md`](../reliability/performance-baseline.md)
- **Limitations.** Threads and sequential separate processes on one machine. Not a multi-node claim.
- **Currency.** Historical offline evidence.

## Workflow routing

- **What was verified.** `workflow-policy-v1` maps component outcomes to exactly one routing outcome by documented precedence and fails closed.
- **How it was verified.** Workflow tests, routing unit checks, and the routing case study.
- **Links.** [`docs/case-studies/from-ai-extraction-to-safe-workflow-routing.md`](../case-studies/from-ai-extraction-to-safe-workflow-routing.md), [`docs/decisions/ADR-015-workflow-state-and-routing-policy.md`](../decisions/ADR-015-workflow-state-and-routing-policy.md), [`src/awre/workflows/routing.py`](../../src/awre/workflows/routing.py)
- **Limitations.** No automatic retry. Failures and replays are not stored as history rows.
- **Currency.** Current with the default suite.

## Actual n8n integration

- **What was verified.** A real pinned n8n process received webhook submissions, forwarded both files and the idempotency key to FastAPI, and returned routed automation responses. AWRE remained the decision engine.
- **How it was verified.** n8n runtime suite, isolated webhook checks, and Day 004 live n8n submissions.
- **Links.** [`docs/case-studies/reliable-external-automation-with-n8n.md`](../case-studies/reliable-external-automation-with-n8n.md), [`docs/verification/day-003-task-003.md`](../verification/day-003-task-003.md), [`integrations/n8n/README.md`](../../integrations/n8n/README.md)
- **Limitations.** Loopback, unauthenticated. No n8n editor screenshot was captured.
- **Currency.** Day 005 Task 003 release-candidate suite: `105 passed, 1095 deselected`, exit 0, 863.61 s.

## Browser testing

- **What was verified.** A real Chromium session loaded the dashboard, submitted documents, opened the inspector, recorded a review decision and confirmed persisted history.
- **How it was verified.** `tests/browser/test_dashboard_browser.py` with marker `dashboard_browser`.
- **Links.** [`docs/verification/day-005-task-001.md`](../verification/day-005-task-001.md), [`docs/verification/day-005-task-002.md`](../verification/day-005-task-002.md)
- **Limitations.** Default CI does not install Chromium. A passing HTML fetch is not a browser execution.
- **Currency.** Day 005 Task 003 release-candidate suite: `15 passed`, exit 0.

## Live Gemini validation

- **What was verified.** One Day 001 smoke test and two Day 004 live n8n workflows. Overbilling experiment B extracted `1400.00` correctly, verified it against the source, compared it with verified contract amount `1250.00`, and required human review.
- **How it was verified.** Bounded live harness with independent expected values. Generation attempts stopped at 4.
- **Links.** [`docs/verification/day-001-windows-setup.md`](../verification/day-001-windows-setup.md), [`docs/verification/day-004-task-003.md`](../verification/day-004-task-003.md), [`docs/verification/evidence/day-004-live-e2e.json`](../verification/evidence/day-004-live-e2e.json), [`docs/decisions/ADR-027-bounded-live-validation.md`](../decisions/ADR-027-bounded-live-validation.md)
- **Limitations.** Two synthetic live workflows are not general accuracy. Paid live experiments were not rerun for this release.
- **Currency.** Historical. Current default execution is offline.

## Static analysis

- **What was verified.** Ruff lint and format, and Mypy on `src/awre`.
- **How it was verified.** Local quality-gate commands and the GitHub Actions quality job.
- **Links.** [`docs/reliability/quality-gates.md`](../reliability/quality-gates.md), [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)
- **Limitations.** Static analysis is not a correctness proof.
- **Currency.** Day 005 Task 002 recorded Ruff and Mypy success. Release-candidate re-execution is recorded in the Task 003 verification note.

## Coverage

- **What was verified.** Combined line and branch coverage of `awre` against `fail_under = 90`.
- **How it was verified.** `pytest --cov=awre --cov-branch`.
- **Links.** [`pyproject.toml`](../../pyproject.toml), [`docs/verification/day-005-task-002.md`](../verification/day-005-task-002.md)
- **Limitations.** Coverage is not a reliability or accuracy score.
- **Currency.** Day 005 Task 003 release-candidate coverage: `91.39%`, exit 0.

## CI

- **What was verified.** GitHub Actions runs the quality job and the default suite on Ubuntu and Windows. The n8n runtime workflow is `workflow_dispatch` only.
- **How it was verified.** Workflow files and published Actions runs.
- **Links.** [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), [`.github/workflows/n8n-runtime.yml`](../../.github/workflows/n8n-runtime.yml), [run 50881638706](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50881638706)
- **Limitations.** CI does not run live Gemini, the dashboard browser suite, or the n8n runtime suite on every push.
- **Currency.** Run [`50921043675`](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/runs/50921043675) for commit `3f50a70` (`v0.1.0`) concluded `success`.

## Security assessment

- **What was verified.** Bandit, pip-audit, ignore rules, loopback bind refusal, upload limits, and a scoped review of local-prototype risks.
- **How it was verified.** Configured Bandit `-ll`, pip-audit, repository safety tests, and the security assessment note.
- **Links.** [`docs/reliability/security-assessment.md`](../reliability/security-assessment.md), [`docs/decisions/ADR-025-engineering-quality-gates.md`](../decisions/ADR-025-engineering-quality-gates.md)
- **Limitations.** Not a penetration test. The API and webhook remain unauthenticated. Absence of reported advisories is not a security proof.
- **Currency.** Historical assessment dated 2026-12-20, plus release hygiene checks recorded in Task 003.

## Offline performance baseline

- **What was verified.** One Windows host, labeled offline provider, 25 samples after 3 warm-ups. Replay made no provider call. Concurrent identical submissions still persisted one workflow, one invoice and one review item.
- **How it was verified.** `scripts/benchmark_workflows.py` with independent correctness checks per scenario.
- **Links.** [`docs/reliability/performance-baseline.md`](../reliability/performance-baseline.md), [`docs/decisions/ADR-026-performance-measurement-policy.md`](../decisions/ADR-026-performance-measurement-policy.md)
- **Limitations.** Not live Gemini latency and not a production throughput target.
- **Currency.** Historical Day 004 measurement. Not re-run for this documentation release unless later recorded.
