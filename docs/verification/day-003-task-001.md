# Day 003 Task 001 verification: persistent storage and atomic transactions

This record contains only results that were observed while doing the task. Anything not run is marked NOT RUN. All data is synthetic. No live API request was made, `.env` was not read or modified, and no database file is committed.

Environment: Windows 10.0.26300, PowerShell, CPython 3.12 in the project virtual environment (`.\.venv\Scripts\python.exe`), SQLite through the standard-library `sqlite3` module.

## Part 1: Baseline and Day 002 closure

| Check | Observed |
| --- | --- |
| `main` against `origin/main` at the start | both `848d1c16a99edb97d707865465b7f1cc77d77cb0` after `git fetch origin` |
| Working tree at the start | clean |
| Baseline suite before any Day 003 change | `719 passed` |
| Day 002 gate D2-021 | updated from PENDING to PASS with the evidence above; the original text is preserved in the row (see `day-002-quality-gate.md`) |
| Day 002 gate D2-020 (`ruff`, `mypy`) | unchanged, **NOT RUN**: `python -m ruff` and `python -m mypy` both print `No module named ...` in this environment (observed again during this task) |
| Day 002 live gate D2-L01 | unchanged, **NOT RUN**; no live request was made in Day 003 |

## Part 2: Test results

Final full regression: `829 passed`, exit 0. It was run twice on the final code, `829 passed in 24.28s` before the mutation runs and `829 passed in 23.61s` after the mutation runs and the last documentation edits (this file's Part 9 included), with no test skipped, deleted or weakened.

| File | Tests | Scope |
| --- | --- | --- |
| `tests/unit/test_persistence_units.py` | 48 | schema, migrations, serialization, constraints, ordinary round trips |
| `tests/integration/test_persistence.py` | 40 | persistent registry and ledger through the real services, fault points, rollback, replay, load validation, isolation of SQLite from the domain packages |
| `tests/integration/test_persistence_concurrency.py` | 13 | threads with separate connections on one file, four scenarios, repeated parametrizations |
| `tests/integration/test_persistence_restart.py` | 5 | separate Python processes, including process deaths at B, E, F and G |
| `tests/integration/test_persistence_demo.py` | 4 | the offline demo and its independent expectations |
| **Total new** | **110** | 719 + 110 = 829 |

The five persistence files taken alone: `110 passed in 18.23s`. Concurrency stability: the 13 concurrency tests passed on each of 6 repeated runs during development. Test ids PER-001 to PER-041 are each referenced by at least one test (checked with a scan script that was not committed).

Independence of expectations: every database assertion reads through a separate read-only SQLite connection that never touches the code under test. Fixture documents and expected values are separate literals. No database layer is mocked.

## Part 3: Database integrity

| Check | Observed |
| --- | --- |
| `PRAGMA integrity_check` after the demo's ten steps | `ok` |
| `PRAGMA foreign_key_check` after the demo's ten steps | 0 violations |
| Foreign keys enforced on every connection | PER-009: a violating insert is refused on separately opened connections, and a deferred foreign key is checked at commit |
| A newer-than-known schema version, a foreign database file, a file that is not a database, a tampered migration record, a failing migration | each refused with an explicit error and the file left unmodified (or fully rolled back); no silent recreation (PER-003 unit tests) |
| Stored flags | `financial_approval = 0`, `payment_action = 0`, `recommendation_only = 1`, `retry_eligible = 0` enforced by `CHECK`; direct SQL that violates them is refused (tests) |
| Database artifacts in Git | none tracked or untracked; `.gitignore` covers `*.db`, `*.db-wal`, `*.db-shm`, `*.db-journal` and the `.sqlite` and `.sqlite3` equivalents (see Part 9) |

Known property, found by a test and recorded rather than hidden: SQLite converts a bound float to text under TEXT affinity before a `CHECK(typeof(x) = 'text')` runs, so that constraint only blocks NULL and BLOB. The real guard against a float amount is that the serializer binds `str(Decimal)` and refuses exponent notation and NaN on both write and load.

## Part 4: Fault injection

Seven fault points are armed one at a time by a test-only injector (`FaultInjector`). Row counts are read by an independent connection. Rows are `invoice_records / deduplication_executions / workflow_executions / review_items`.

| Point | Where | Outcome observed | Rows after the failure | Retry |
| --- | --- | --- | --- | --- |
| A `before_invoice_registration` | before the invoice insert | `RETRYABLE_FAILURE`, rolled back | 0 / 0 / 0 / 0 | runs as a first execution and succeeds |
| B `after_invoice_registration` | after the invoice insert | rolled back | 0 / 0 / 0 / 0 | succeeds |
| C `after_dedup_result` | after the dedup result row | rolled back | 0 / 0 / 0 / 0 | succeeds |
| D `after_workflow_result` | after the workflow result and events | rolled back | 0 / 0 / 0 / 0 | succeeds |
| E `after_review_item` | after the review item | rolled back | 0 / 0 / 0 / 0 | succeeds |
| F `before_commit` | just before `COMMIT` | rolled back | 0 / 0 / 0 / 0 | succeeds |
| G `after_commit` | after `COMMIT`, before the caller returns | `RETRYABLE_FAILURE` with `COMMIT_OUTCOME_UNCERTAIN` | all committed (1 / 1 / 1 / 1) | returns `IDEMPOTENT_REPLAY` with no new rows and no provider call |

Other observed failures: a busy write lock at the start of the transaction gives `TRANSACTION_NOT_STARTED` (retryable, nothing written); a dropped table makes the registration roll back and is never reported as success (PER-027); a refused deferred-foreign-key commit is rolled back and reported as such (PER-022).

Process deaths (a worker calls `os._exit(86)` with no rollback and no `finally`) were delivered at B, E, F and G. After deaths at B, E and F the next process found an empty database that passes `integrity_check` and completed the key. After a death at G it found the committed rows and replayed them.

## Part 5: Concurrency

Real file database, one connection per thread, a barrier that holds every worker after its lock-free ledger read and before any write, 4 workers.

| Scenario | Observed |
| --- | --- |
| Same key, identical request | one first execution, the others `IDEMPOTENT_REPLAY`; exactly 1 invoice, 1 workflow result, 1 review item |
| Same key, different requests | one stored; the others `IDEMPOTENCY_CONFLICT`; exactly 1 invoice row |
| Different keys, same invoice | one `READY_FOR_HUMAN_REVIEW` or `BUSINESS_EXCEPTION`, the others `DUPLICATE_BLOCKED`; exactly 1 invoice row |
| Different keys, different invoices | all stored; invoice count equals request count |

Not prevented, and observed: concurrent identical requests can each call the provider. In the demo's step 10 four workers made 8 provider calls (two documents each) while exactly one invoice was registered.

## Part 6: Mutation experiments

Procedure: a temporary driver (not committed) applied one deliberate change to one file, ran the full suite, ran an independent probe, restored the original bytes in a `finally` block and compared the SHA-256 before and after. The working tree uses CRLF, so the driver matches the file's own line ending. The runs below are on the final 829-test suite.

| Mutation | File | Result | Restored SHA matches |
| --- | --- | --- | --- |
| A: each store operation commits on its own inside the finalization transaction | `src/awre/persistence/unit_of_work.py` | exit 1; 9 failed, 820 passed; PER-019, 027, 033, 035, 041 | yes |
| B: the durable ledger lookup always returns not found | `src/awre/persistence/ledger.py` | exit 1; 30 failed, 799 passed | yes |
| C: remove UNIQUE on the invoice identity digest | `src/awre/persistence/migrations.py` | exit 1; 1 failed, 828 passed; PER-010 | yes |
| C2: remove UNIQUE on the content hash | `src/awre/persistence/migrations.py` | exit 1; 1 failed, 828 passed; PER-011 | yes |
| D (extra): skip the in-transaction recheck of the workflow key | `src/awre/workflows/service.py` | exit 1; 3 failed, 826 passed; PER-025 | yes |

What the independent probes observed under each mutation:

- **A**: after faults D and E, one invoice and one dedup result were committed with 0 workflow results and 0 review items. After fault F everything was committed (1 / 1 / 1 / 9 events / 1) while the caller was told the transaction was rolled back. This is the failure the atomic boundary exists to prevent.
- **B**: the replay was still `IDEMPOTENT_REPLAY` and the rows were still correct, but the replay made 2 provider calls. Other layers (the UNIQUE constraint, first-writer-wins and the invoice-level key) caught the error afterwards; only the call-count assertions exposed it.
- **C and C2**: the service still returned `DUPLICATE_BLOCKED` under a new key (invoice rows stayed at 1), because the deduplication service checks before inserting. Only the test that inserts through raw SQL noticed. An earlier version of the PER-010 and PER-011 tests passed under the mutation for the wrong reason (a deferred foreign key refused the row first); they were strengthened and then failed as they should.
- **D**: the final rows were correct; the losers were classified `DEDUPLICATION_KEY_CONFLICT` by the invoice-level layer instead of the workflow-level code, which is what PER-025 pins.

An earlier run of mutation A on the 828-test suite (before the last test was added) gave 10 failed; B, C, C2 and D gave the same numbers as above. After each restoration `git status` showed only the intended changes, and a search found no mutation marker (Part 9).

Limits: five single-point mutations on one file each. This does not show that every defect would be caught. A mutation that removes both a constraint and the service-level check was not run.

## Part 7: Demo

`.\.venv\Scripts\python.exe scripts\offline_persistence_demo.py` exited 0. The last lines of its output: `Temporary database removed: yes` and `All steps matched the independently written expectations: yes`. Summary table as printed (rows are invoices, workflow results, review items):

| Step | Outcome | Rows | Provider calls |
| --- | --- | --- | --- |
| 1 | READY_FOR_HUMAN_REVIEW | 1, 1, 1 | 2 |
| 2 | RELOADED_EQUAL (after a simulated restart) | 1, 1, 1 | 0 |
| 3 | DUPLICATE_BLOCKED | 1, 2, 1 | 2 |
| 4 | IDEMPOTENT_REPLAY | 1, 2, 1 | 0 |
| 5 | IDEMPOTENCY_CONFLICT | 1, 2, 1 | 0 |
| 6 | RETRYABLE_FAILURE (fault before commit) | 1, 2, 1 | 2 |
| 7 | BUSINESS_EXCEPTION (retry of step 6) | 2, 3, 2 | 2 |
| 8 | RETRYABLE_FAILURE (uncertain, fault after commit) | 3, 4, 3 | 2 |
| 9 | IDEMPOTENT_REPLAY (retry of step 8) | 3, 4, 3 | 0 |
| 10 | one registered, three blocked (four threads) | 4, 8, 4 | 8 |

`integrity_check` was `ok` and `foreign_key_violations` was 0 at the end. Extraction in the demo is simulated.

## Part 8: Defects found in this task's own implementation

1. A busy write lock produced a non-retryable `PROCESSING_FAILED`. Fixed with `TransactionNotStartedError` and the retryable reason code `TRANSACTION_NOT_STARTED` (PER-034).
2. `open_stores` took a write lock on every open, so a concurrent test with a 1 ms timeout failed with "database is locked". Fixed with a read-only verification fast path; the write path rechecks under `BEGIN IMMEDIATE`.
3. Money text in exponent notation (`1.25E+3`) loaded successfully. Fixed: canonical plain-digit text is required on write and on load.
4. A wrong premise: `CHECK(typeof = 'text')` does not reject floats. The test and the documentation were corrected (Part 3).
5. Mutation C showed that the first uniqueness tests passed for the wrong reason (Part 6).
6. Test-authoring mistakes found and fixed: a first-execution case ran after a seed, and an expected invoice count was miscounted.

## Part 9: Security and repository checks

Checks run over the 31 files that make up the change (9 modified, 22 new, listed by `git diff --name-only` and `git ls-files --others --exclude-standard`), before the commit:

| Check | Observed |
| --- | --- |
| Secret patterns (Google-style key prefix, private-key header, `key`/`secret`/`token`/`password` assignments with a 16+ character value) over the 31 files | no match |
| Email addresses other than the GitHub noreply form in the 31 files | none |
| `.env` ignored | `git check-ignore -v .env` prints `.gitignore:2:.env`; `git ls-files .env` is empty; `.env` is not in the file list. Its contents were not read. |
| Database artifacts (`.db`, `.sqlite`, `.sqlite3` with or without `-wal`, `-shm`, `-journal`) tracked or untracked outside ignore rules | none; none on disk outside `.venv` after the runs |
| Mutation markers or leftover mutations in `src/awre/persistence` and `src/awre/workflows` | none (the single `mutat` text match is a Day 002 docstring about not mutating the run); the five mutated files were restored with matching SHA-256 |
| Byte-order mark and non-ASCII bytes in the two files that were edited through PowerShell (`tests/persistence_helpers.py`, `tests/unit/test_persistence_units.py`) | none in either |

Git prints "CRLF will be replaced by LF" warnings for the modified files; this is the existing `core.autocrlf` behavior on this host and not a content change.

The commit and publication result is reported in the final report of the task, not in this file, because it happens after this file is written.

## Part 10: Known limitations

- One SQLite file on one machine. Not distributed, no replication, no backup, no migration downgrade.
- Not exactly-once. Concurrent identical requests may each call the provider, and a retry after a failure can repeat provider calls.
- Failures (`RETRYABLE_FAILURE`, `PROCESSING_FAILED`) and replays are not stored; only the five stored outcomes are.
- Idempotency keys are kept indefinitely; there is no automatic expiry.
- Evidence quotes are stored in plain text. This is not a privacy-safe production store. No encryption, no access control, no retention policy, no tamper evidence.
- Concurrency was tested with threads (separate connections) and sequential separate processes. Simultaneous multi-process writers, network file systems and other platforms were not tested. `busy_timeout` exhaustion is reported as a retryable failure, not retried automatically.
- Review items are stored. Nothing reads, resolves or approves them.
- FastAPI, n8n, webhooks, a dashboard, extraction caching, automatic key expiry and financial approval are **NOT IMPLEMENTED**.
- `ruff` and `mypy` are **NOT RUN**.
- No live Gemini request was made in this task. This is not a production-readiness claim.
