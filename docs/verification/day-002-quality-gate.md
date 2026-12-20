# Day 002 quality gate

Date of execution: 2026-12-20. Host: Windows 10.0.26300, PowerShell 5.1, CPython 3.12.10 (`.venv`).

Status values: **PASS**, **FAIL**, **PENDING**, **NOT RUN**, **NOT IMPLEMENTED**. A status is **PASS** only where the evidence column names a result that was observed. Day 002 covers business validation (Task 001), duplicate detection and idempotency (Task 002), and workflow orchestration and exception routing (Task 003). Details are in `day-002-task-001.md`, `day-002-task-002.md` and `day-002-task-003.md`.

## Offline Day 002 gate

| ID | Check | Status | Evidence |
| --- | --- | --- | --- |
| D2-001 | Repository continuity | PASS | After `git fetch`, local `main` and `origin/main` are both `3be0607754c44bdf785a8ce6ce634ea22d0150f8`, ahead/behind `0 0`. The baseline suite reported `445 passed` before Task 003 code. |
| D2-002 | Full offline regression passes | PASS | `python -m pytest`: `719 passed`, exit `0` (445 baseline + 110 workflow integration + 161 workflow unit + 3 demo). |
| D2-003 | Requirements and traceability precede and match the implementation | PASS | REQ-022 to REQ-025 and WF-001 to WF-040 are in `docs/requirements/requirements.md`. A scan of the test files found every identifier WF-001 to WF-040 referenced (WF-014 is inside `test_wf_013_014_*`). |
| D2-004 | State transitions are explicit and invalid ones rejected | PASS | WF-028: all 49 ordered state pairs checked against a table written independently in the test; rejected moves leave the machine unchanged; `ROUTED` is terminal. |
| D2-005 | Routing fails closed | PASS | Unit test enumerates every business outcome and every duplicate classification plus missing and unrecognized values: `READY_FOR_HUMAN_REVIEW` is reachable by exactly one combination. WF-030 injects unknown component outcomes and a defective router; both give `PROCESSING_FAILED`. |
| D2-006 | An AI extraction error is not a business finding | PASS | WF-007 to WF-010 and demo step 2: `SOURCE_VERIFICATION_REQUIRED`, business rules `BLOCKED`, duplicate stage `SKIPPED`, registry unchanged. Demo step 3 shows the genuine discrepancy as `BUSINESS_EXCEPTION`. |
| D2-007 | Duplicates create no second record or review item | PASS | WF-017, WF-018, WF-020: `DUPLICATE_BLOCKED`, registry and review item count unchanged. Mutation B (duplicate review items) was detected. |
| D2-008 | Workflow idempotency | PASS | WF-021 to WF-025, WF-039: replay returns the original with no provider call and no new review item; a different invoice, contract or policy version under the same key is `IDEMPOTENCY_CONFLICT` before any provider call. Mutation C (contract excluded from the fingerprint) was detected. |
| D2-009 | Recovery after a failure between the two stores | PASS (in-memory scope) | WF-027: a ledger commit failure after registration gives `RETRYABLE_FAILURE`; a retry creates no second record and exactly one review item. The same test asserts that provider calls recur. Not exactly-once, not cross-store atomic. |
| D2-010 | Exception categories and retry disposition explicit | PASS | WF-033: all 15 categories checked against a literal table. Timeout, rate limit and unavailable are retryable; authentication and configuration are not. Unknown provider categories fail non-retryable. |
| D2-011 | No automatic retry | PASS | WF-033 asserts one provider call per document after a retryable failure. There is no retry loop in the package. |
| D2-012 | Results and review items carry no approval or payment | PASS | WF-035 and unit tests: `financial_approval` and `payment_action` are `Literal[False]`; constructing them with `True` is rejected. No confidence scores are stored. |
| D2-013 | Execution evidence is ordered and honest | PASS | WF-031 and WF-032: consecutive sequence numbers, consistent previous and next states, events only for executed stages, document identities and component references correct. |
| D2-014 | Mutation experiments detect defects | PASS (limited scope) | Four single-line mutations on the 719-test suite, all detected: A 23 failed, B 10 failed, C 5 failed, D 2 failed, each exit 1; each file restored with an identical SHA-256; final regression `719 passed`. Mutation A was stopped by the result invariants rather than by the router; B surfaced as a `KeyError` absorbed by the safety net. A mutation defeating both layers was not run. |
| D2-015 | Offline demo reproducible | PASS | `python scripts/offline_workflow_demo.py` exit `0`, all 10 steps matched. WF-040 repeats the expected table as literals and checks two runs match apart from IDs and timings. |
| D2-016 | Provider, framework, database and n8n independence | PASS | WF-034 scans the imports of every module in `awre.workflows` with `ast`. |
| D2-017 | No secrets tracked | PASS (pattern-based) | Scan of the final 24-file change set (also run earlier on 22 files, same result): no `AIza`-shaped string, no private key block, no non-empty `GEMINI_API_KEY=` assignment (one multiline false positive checked line by line), globally configured email absent. The key itself was not read. |
| D2-018 | `.env` ignored and untracked | PASS | `git check-ignore -v .env` matches `.gitignore:2`; `git ls-files .env` empty; `git log --all -- .env` empty. |
| D2-019 | Documentation updated and honest | PASS | README, architecture overview (with Mermaid workflow diagram), requirements and traceability, learning notes, ADR-015, ADR-016, case study and the Task 003 verification record. Day 003 and later are marked **NOT IMPLEMENTED**. |
| D2-020 | Static analysis (`ruff`, `mypy`) | NOT RUN | Neither tool is installed in this environment. No lint or type-check result is claimed. |
| D2-021 | Git commit and publication | PASS (closed in Day 003 Task 001; was PENDING at the time of writing) | Original entry, kept: "The commit and push happen after this file is written. Their result and hashes are reported in the final report of this task." Closure, observed at the start of Day 003 Task 001 after `git fetch origin`: `git rev-parse HEAD` and `git rev-parse origin/main` both print `848d1c16a99edb97d707865465b7f1cc77d77cb0` (`Add Day 002 Task 003: workflow orchestration and exception routing`). The commit's author and committer are the GitHub noreply identity `kotb93021 <291901485+kotb93021@users.noreply.github.com>`. The working tree was clean and the baseline suite reported `719 passed` before any Day 003 code. |

## Live and out-of-scope gates

| ID | Check | Status | Evidence |
| --- | --- | --- | --- |
| D2-L01 | Workflow run against live Gemini | NOT RUN | All extraction in Day 002 is simulated by an offline scripted provider. The only live evidence in the project is the single Day 001 smoke test (`day-001-quality-gate.md`, GATE-009). |
| D2-L02 | Persistence across restarts | NOT IMPLEMENTED | Registry, ledger and review items are in memory. |
| D2-L03 | Distributed or exactly-once idempotency | NOT IMPLEMENTED | Single process, separate locks per store, no cross-store atomicity. |
| D2-L04 | API, n8n, dashboard, approval interface, notifications | NOT IMPLEMENTED | Day 003 and later. |
| D2-L05 | Payment handling or financial approval | NOT IMPLEMENTED | Prohibited by the types; no subsystem exists. |

## Addendum written in Day 003 Task 001

The rows above are kept as they were written, apart from D2-021, whose original text is preserved inside the updated row. Two statements in this file describe the Day 002 scope and are now partly superseded for an **optional** mode, without being changed: D2-L02 (persistence across restarts) and the "no cross-store atomicity" part of D2-L03. Day 003 Task 001 adds a durable SQLite mode and an atomic finalization transaction for one file on one machine; see `day-003-task-001.md`. The in-memory implementation, which is what this gate verified, is unchanged and remains the default. D2-020 (`ruff` and `mypy`) is still **NOT RUN**, and D2-L01 (a workflow run against live Gemini) is still **NOT RUN**.

## Reading this gate

- A passing offline gate shows that the documented behavior holds for the synthetic fixtures and the in-memory implementation. It is not evidence of production readiness, accuracy on real documents, or behavior under a live provider.
- D2-014 describes what was observed, including which layer prevented the unsafe result in Mutation A. It does not claim that every possible defect would be caught.
