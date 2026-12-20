# Day 002 Task 003 verification: workflow orchestration and exception routing

Date: 2026-12-20. Host: Windows 10.0.26300, PowerShell 5.1, CPython 3.12.10 (`.venv`).

This record contains only results that were observed in this session. Items that were not run are labeled. All AI extraction output used in tests and demos is **simulated** by an offline scripted provider. No live Gemini request was made, no API key was used, and `.env` was not read or modified.

## Scope

Implemented:

- `src/awre/workflows/` (`states`, `decisions`, `models`, `routing`, `ledger`, `service`): explicit state machine, routing policy `workflow-policy-v1`, 15 exception categories with a retry disposition table, workflow-level idempotency (request fingerprint, in-memory ledger, replay, key conflict, recovery after registration), structured results, in-memory review items, and ordered execution events.
- Small additive changes to existing code: read-only `policy_version` properties on `BusinessValidationService` and `DeduplicationService`; three offline providers in `src/awre/extraction/providers/scripted.py` (`ScriptedByKindProvider`, `FailingScriptedProvider`, `RawResponseProvider`). No existing behavior was changed.
- Tests WF-001 to WF-040, a test helper module, and `scripts/offline_workflow_demo.py`.

Requirements: REQ-022 to REQ-025 (new), with updates to REQ-009, REQ-010, REQ-011 and REQ-014 coverage. The requirements, acceptance criteria and traceability rows were written before the implementation. Decision records: `docs/decisions/ADR-015-workflow-state-and-routing-policy.md`, `docs/decisions/ADR-016-workflow-idempotency-and-recovery.md`.

Not implemented (and not claimed): persistence, API or web framework, n8n, dashboard, approval interface, persistent review queue, notifications, payment or financial approval, automatic retry, distributed idempotency, cross-store atomicity, live Gemini execution of the workflow, PDF vision, Day 003 and later.

## Part 1: Repository continuity and baseline

Observed at the start of the task: local `main`, `origin/main` and `3be0607` were identical ("Add Day 002 Task 002: duplicate detection and idempotency") with a clean working tree. The baseline suite before any Task 003 change reported `445 passed`.

## Part 2: Automated test results

Final full offline regression: **`719 passed`**, exit code `0`.

| Source | Tests |
| --- | --- |
| Baseline (Day 001 and Day 002 Tasks 001 and 002) | 445 |
| `tests/integration/test_workflows.py` | 110 |
| `tests/unit/test_workflow_units.py` | 161 |
| `tests/integration/test_workflow_demo.py` (WF-040) | 3 |
| Total | 719 |

Integration, unit and demo counts were observed by running each file on its own (`110 passed`, `161 passed`, `3 passed`). Every identifier WF-001 to WF-040 is referenced by at least one test (WF-013 and WF-014 share a parametrized test, `test_wf_013_014_*`).

Test independence:

- The components under test run for real. Only the provider boundary (an offline scripted provider that counts calls) and injected faults (a faulty ledger, registry fault hooks, a raising provider, stub components for fail-closed tests) are replaced.
- Expected values are literals in the tests or come from the JSON fixtures: the full transition table (all 49 state pairs), the retry disposition for each of the 15 categories, the provider category map, the 14-cell routing matrix, the hand-written canonical fingerprint text, the demo summary table. None is computed by the function under test.
- Concurrency tests use 12 threads for the workflow (same key, different keys) and 20 threads for the ledger.
- No test imports a provider SDK and none makes a network request. The suite does not read `.env`.

Notable design checks:

- `READY_FOR_HUMAN_REVIEW` is reachable by exactly one input combination (business rules passed and a new invoice). A test enumerates every business outcome and every duplicate classification, plus missing and unrecognized values.
- A replay or key conflict makes no provider call; a different key does (call counts asserted).
- After a ledger commit failure post-registration, a retry makes provider calls again, reaches the duplicate result by replay, adds no second registry record and exactly one review item.
- Result invariants reject 19 inconsistent combinations built from real results.

Lint and type-check: `ruff` and `mypy` are not installed in this environment and were **not run**. No lint or type-check result is claimed.

## Part 3: Mutation experiments

Procedure: a temporary driver script (not committed) applied exactly one single-line mutation to one file, ran the full suite, restored the original bytes in a `finally` block, and compared SHA-256 before and after. The working-tree files use CRLF line endings, so the driver matches the file's own line ending. A first driver run asserted its own precondition ("target occurs 0 times") before changing anything; it was fixed and rerun. The first run also passed an extra `-q` that suppressed pytest's summary line, so all runs were repeated; only the reruns on the final 719-test suite are reported.

Baseline SHA-256 (unchanged after every run):

- `routing.py`: `005F5D6ED5B3D9F622BD640D9684369A854B3E6F83D4D8ABAFB2AE3CFE197AB3`
- `service.py`: `2A61F1AC8D0D8DB766CBC099457BD355F2FF2BB57C5F99D0096E3F126F965709`
- `models.py`: `F870A3D9E016754AFB72BFC5CE807713E5BA2C68A87392C95F18C633429F82CF`

| Mutation | Change | Result | Failure types |
| --- | --- | --- | --- |
| A: fail-open routing | In `routing.py`, the source-verification branch returns `RoutingDecision(READY_FOR_HUMAN_REVIEW, …)` instead of the verification decision | 23 failed, 696 passed, exit 1 | 20 `AssertionError`, 2 bare `assert` (the demo tests), 1 `IndexError` (test code indexing an empty review item list) |
| B: duplicate bypass | In `service.py`, `if outcome in REVIEW_ITEM_OUTCOMES` becomes `… or outcome is RoutingOutcome.DUPLICATE_BLOCKED` | 10 failed, 709 passed, exit 1 | 8 `AssertionError`, 2 bare `assert` (the demo tests) |
| C: contract excluded from fingerprint | In `models.py`, the `"contract_sha256"` entry is removed from the canonical request | 5 failed, 714 passed, exit 1 | 3 `AssertionError`, 2 bare `assert` (the demo tests) |
| D (supplementary): unknown business outcome accepted | In `routing.py`, `if not may_continue_to_deduplication(business):` becomes `if False:` | 2 failed, 717 passed, exit 1 | 2 `AssertionError` |

Failed tests include, for A: WF-007 to WF-010 and the stored-replay test for source verification; for B: WF-017, WF-018, WF-020, WF-025 and the replay scenario for duplicates; for C: WF-023 (changed contract under an existing key), the hand-built canonical-form test and the per-component fingerprint test; for D: the two unknown-outcome fail-closed tests of WF-030. The two demo tests (WF-040) also failed under A, B and C.

After every restoration the checksum matched, no `MUTATION` marker remained in `src`, `scripts` or the workflow tests, and the final full regression reported `719 passed` (exit 0, observed after restoration).

What the mutations actually showed, stated honestly:

- **A was stopped by the second layer, not the first.** A separate probe applied the mutation and ran one source-verification case. The observed result was `PROCESSING_FAILED` with reason codes `RESULT_INVARIANT_VIOLATION` and `REJECTED_OUTCOME_READY_FOR_HUMAN_REVIEW`, zero review items and an empty registry. The result model's invariants rejected the unsafe routing, so READY did not leak. The tests still fail on the wrong outcome, and the unit test that enumerates the routing function fails directly on the changed router. A mutation that defeated both layers was not run.
- **B surfaced as a crash that the safety net absorbed.** The probe produced `PROCESSING_FAILED` with `UNEXPECTED_COMPONENT_ERROR` and `ERROR_TYPE_KeyError` for a duplicate submission (one review item in the ledger from the first run, none added). The tests assert the specific outcomes, so the defect is detected, but the detection path was crash-then-fail-closed, not a clean wrong answer. This is recorded rather than counted as proof of correct duplicate handling.
- **The `IndexError` in A** comes from test code (`review_items()[0]` on an empty tuple) as a consequence of the failed closed result. It is a secondary effect of a failure the test would have reported anyway.
- **C is detected by three tests plus the demo**, including a unit test whose expected canonical text is written by hand. WF-023 alone catches a changed contract because the test uses two real contracts with different bytes.

## Part 4: Offline demonstration

`python scripts/offline_workflow_demo.py` (observed, exit 0). The output labels all extraction SIMULATED, states that no API key is used and that the registry and ledger are in memory only, and shows per step the stage results, routing outcome, reason codes, retry eligibility, provider calls, registry size, review item count and replay references.

| Step | Scenario | Routing outcome | Retry | Registry | Reviews | Provider calls |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Valid new invoice | `READY_FOR_HUMAN_REVIEW` | no | 1 | 1 | 2 |
| 2 | Incorrect AI extraction (simulated total 9999.00) | `SOURCE_VERIFICATION_REQUIRED` | no | 1 | 2 | 2 |
| 3 | Genuine business discrepancy | `BUSINESS_EXCEPTION` | no | 2 | 3 | 2 |
| 4 | Exact duplicate, new key | `DUPLICATE_BLOCKED` | no | 2 | 3 | 2 |
| 5 | Business duplicate | `DUPLICATE_BLOCKED` | no | 2 | 3 | 2 |
| 6 | Conflicting duplicate | `DUPLICATE_CONFLICT` | no | 2 | 4 | 2 |
| 7 | Provider timeout (simulated) | `RETRYABLE_FAILURE` | **yes** | 2 | 4 | 2 |
| 8 | Idempotent replay of step 1 | `IDEMPOTENT_REPLAY` | no | 2 | 4 | 0 |
| 9 | Step 1 key, different invoice | `IDEMPOTENCY_CONFLICT` | no | 2 | 4 | 0 |
| 10 | Step 1 key, different contract | `IDEMPOTENCY_CONFLICT` | no | 2 | 4 | 0 |

The summary line reports `All steps matched the independently written expectations: yes`. The expectations are in the demo and repeated as literals in the WF-040 test, which also checks that two runs are identical apart from IDs and timings and that the output contains the SIMULATED labels. Steps 8 to 10 show a replay reference to the original execution. Final state: registry size 2, review items 4. The demo was also detected by the mutation runs A, B and C (its two WF-040 tests failed).

## Part 5: Security and safety checks

All checks below were observed. They are pattern-based and do not read the API key.

- `.env`: `git check-ignore -v .env` reports it ignored by `.gitignore` line 2. `git ls-files .env` lists no entry. `git log --all -- .env` lists no commit. It does not appear in `git status`. It was not read or modified.
- Pre-commit scan of the change set (22 files in the first scan; the same scan was repeated on the final 24 files after the documents were written, with identical results): no `AIza`-shaped string; no private key block; no non-empty `GEMINI_API_KEY=` assignment (a first multiline pattern flagged `README.md` line 84 as a false positive; a line-by-line check showed the value after `=` has length 0, the documented empty placeholder); the globally configured email address does not appear in any outgoing file; no UTF-8 BOM and no NUL bytes; no BOM or CR in `tests/fixtures` or `samples` text fixtures.
- No real credentials, no network request and no live Gemini call were made in tests or demos.
- Approval flags: `financial_approval` and `payment_action` are `Literal[False]` on the workflow result and the review item. WF-035 checks every result, event and review item, and unit tests show that constructing them with `True` is rejected.
- Documents remain untrusted data: the workflow reads documents only through the existing ingestion, and no document text is placed in results or events.
- The repository-local Git identity is the noreply address `291901485+kotb93021@users.noreply.github.com`. The Git commit and publication status is recorded in the final report of this task, not in this file, because it is created after the file.

## Known limitations

- **In memory only.** The registry, the ledger and the review items are discarded when the process exits.
- **Not distributed, not exactly-once.** One process-wide lock per store. The registry and the ledger commit separately, so there is no cross-store atomicity. Recovery after a ledger failure is retry plus idempotent registration.
- **Provider calls may recur.** A retry after any failure, including a ledger failure after registration, calls the provider again. A replay and a key conflict do not. Extraction is not memoized.
- **No automatic retry.** `retry_eligible` is advice to a caller.
- **A consumed key stays consumed.** After `SOURCE_VERIFICATION_REQUIRED`, a corrected document needs a new key; under the old key it is an `IDEMPOTENCY_CONFLICT`.
- **Business-exception registration is a demonstration policy.** A verified but business-invalid new invoice is registered as seen.
- **Two review items can exist for one underlying document problem** if it is resubmitted under a new key while still failing source verification, because that outcome never registers an identity.
- **Mutation coverage is limited.** Four single-line mutations were run. A mutation that defeats both the router and the result invariants was not run.
- **No lint or type check** (`ruff`, `mypy`) was run.
- **The workflow was not exercised against live Gemini.** The only live evidence in the project is the single Day 001 smoke test.
- **Demonstration policy only.** `workflow-policy-v1` is not an accounting, legal or fraud policy.
