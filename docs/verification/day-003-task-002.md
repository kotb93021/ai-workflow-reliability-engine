# Day 003 Task 002 verification: FastAPI backend and human review management

Environment: Windows 10.0.26300, PowerShell 5.1, CPython 3.12.10, virtual environment `.venv`. Every number below was observed in this session; where something was not run, it says so. All documents are synthetic. No live provider call, no `.env` read and no network request to a third party was made in this task.

## Part 1: Baseline and architecture review

| Item | Observed |
| --- | --- |
| Starting commit | `af6cbf3` (local `main` equal to `origin/main`, clean tree, verified at the start of the task) |
| Baseline suite | 829 passed |
| Reused unchanged | ingestion, extraction contracts, verification, `BusinessValidationService`, `DeduplicationService`, `WorkflowService`, `awre.persistence` stores and unit of work |
| Added | `awre.api`, `awre.reviews`, `awre.persistence.reviews`, `awre.persistence.reads`, `awre.extraction.providers.offline_demo`, migration version 2 |
| Small changes to existing modules | `awre.config.use_settings` (a context-local settings override so the offline API never reads `.env`), `SqliteSession.read()` (consistent read snapshot), two review fault points, `MIGRATIONS = (V1, V2)` |

Requirements REQ-038 to REQ-049, the acceptance criteria, API-001 to API-052 and REV-001 to REV-011 were written in `docs/requirements/requirements.md` before the implementation; their traceability status is now "Implemented; offline verified" (after the tests passed).

## Part 2: Dependencies

`pyproject.toml` extras: `api` = `fastapi==0.168.3`, `uvicorn==0.58.0`, `python-multipart==0.0.37`; `dev` = `pytest==9.2.0`, `httpx==0.29.0`. Core dependencies are unchanged (`pydantic==2.14.4`, `pypdf==7.4.2`, `google-genai==3.12.0`). `pip list` in this environment reported: fastapi 0.168.3, uvicorn 0.58.0, python-multipart 0.0.37, httpx 0.29.0, pydantic 2.14.4, pypdf 7.4.2, google-genai 3.12.0, pytest 9.2.0, starlette 1.11.2, anyio 4.16.0, h11 0.16.0. Install command: `pip install -e ".[api,dev]"`. No paid service was added.

## Part 3: Test results

| Run | Command | Result |
| --- | --- | --- |
| Baseline (before the task) | `.\.venv\Scripts\python.exe -m pytest` | 829 passed |
| Final regression | `.\.venv\Scripts\python.exe -m pytest` | **1016 passed**, exit code 0, 87.96 s (run before the documentation was finished) |
| Final regression, repeated after all documentation edits | the same command | **1016 passed**, exit code 0, 149.53 s |

New test files and the number of tests collected in each:

| File | Tests | Covers |
| --- | --- | --- |
| `tests/unit/test_review_domain.py` | 29 | REV-001 to REV-003 |
| `tests/integration/test_review_store.py` | 14 | REV-004 to REV-011, API-035 and API-036 at store level, a concurrency test |
| `tests/unit/test_api_units.py` | 51 | settings, sanitization, content detection, outcome table, import boundaries, no `.env`, catalog, launcher, exact routes (API-016, API-045, API-047 to API-050, API-052 among others) |
| `tests/integration/test_api_workflows.py` | 68 | API-001 to API-025, API-040 to API-043, API-045, API-046 |
| `tests/integration/test_api_reads.py` | 23 | API-026 to API-039, API-044, read-path failure mapping, tampered-row handling |
| `tests/integration/test_api_demo.py` | 2 | API-051 (runs the demo as a subprocess) |

829 + 187 new tests = 1016. Every identifier API-001 to API-052 and REV-001 to REV-011 has at least one test (checked by listing the test names against the requirement tables).

How the tests are built: the real FastAPI application through an HTTP test client, real SQLite files in temporary directories, the real workflow components; only the extraction provider and named fault points are replaced. Expected values are literals in the tests; database state is read through a separate read-only connection with plain SQL; there are no database mocks. The migration upgrade tests create a real version 1 database with the real workflow code and compare every version 1 row before and after.

### Existing tests changed (deliberate requirement change, not weakening)

The schema moved from version 1 to version 2, so assertions that pinned "the schema is version 1" were updated to the new requirement and the new objects, with nothing skipped or deleted:

- `tests/unit/test_persistence_units.py`: expected tables and indexes now include `review_states`, `review_decisions` and their indexes; `initialize()` returns 2; the migration record has two entries; the "newer schema" probe now uses version 3; the persistence-package import allow-list gained `reads.py` and `reviews.py`.
- `tests/integration/test_persistence.py`: migration lists `[1]` -> `[1, 2]` and `[1, 99]` -> `[1, 2, 99]`.
- `tests/integration/test_persistence_restart.py`: `schema_version() == 2`.
- `tests/persistence_helpers.py`: added helpers (`dump_v1_tables`, `make_v1_database_with_cases`) used by the new tests.

All 829 baseline test functions still pass in the final run (three of those files were updated as listed above).

## Part 4: Migration

Migration 2 ("review state and decision history") adds `review_states`, `review_decisions`, two indexes, two append-only triggers on `review_decisions`, a back-fill of `OPEN` / version 1 for existing review items, and an `AFTER INSERT` trigger on `review_items` that creates the state row in the same transaction. Checksums observed from the code:

- version 1: `adc2db137bda5292c8cae7d02c3086da12357be4cd8bc647250b477b8edf6b88` (pinned by REV-009 and unchanged)
- version 2: `17d80a68a825cb6db41a10d7eed54cca0b2e053dd9d000356dacf71f1c99614d`

REV-010 and API-038: a database made by migration 1 alone, holding three real results (`READY_FOR_HUMAN_REVIEW`, `BUSINESS_EXCEPTION`, `DUPLICATE_CONFLICT`), starts under the API, reports schema version 2, lists three `OPEN` / version 1 reviews and keeps all version 1 rows byte-identical (including after a decision). REV-006: the database itself refuses an `UPDATE` or `DELETE` of a decision. REV-007: it refuses an actor other than `UNAUTHENTICATED_LOCAL_REQUEST` and any non-zero approval or payment flag.

## Part 5: Defects found in this task's own work

Found by the tests or by observation, fixed before the final run:

1. **Coercion of `expected_version`.** The first version of the decision request accepted the string `"1"` as version 1. A test sent `"1"`, `1.0` and `true`; the field is now a strict integer and all three are 422.
2. **Gemini mode did not fail fast.** The first factory did not check the required variables. Added an explicit check; the error names only the variable names.
3. **FastAPI's `max_body_size`** returns a plain-text 413 and so breaks the error contract; replaced by a counting ASGI middleware.
4. **A flaky assertion of my own.** `"401" not in response.text` in API-022 failed once in a full run (1015 passed, 1 failed) because a random hexadecimal identifier in the response contained `401`. The assertion now searches for the leaked phrase (`invalid key`). A second full run passed.
5. **Wrong expectations in my own new tests** (fixed after looking at the real behavior and confirming that behavior is the specified one): the misread invoice's business report is present with every rule `BLOCKED` (four by the input gate, `RULE-005` as `REQUIRED_INFORMATION_INCOMPLETE`) rather than absent; a storage failure during a review decision maps to `DATABASE_UNAVAILABLE`, not a workflow code; one provider call count.
6. **Non-ASCII key test** originally used `pytest.skip`; replaced by a raw-bytes header test so nothing is skipped.

## Part 6: Controlled mutation experiments

Procedure: record the SHA-256 of each file, make one visible edit, run the six API test files (185 tests at the time) with `pytest <files> --no-header -rf --tb=line -p no:cacheprovider`, run an independent probe script that calls the application and reads the database with plain SQL, restore the edit, compare SHA-256. A first attempt to drive all mutations from one scratch script was blocked by the tool's auto-review (it rewrites repository files from outside the repository); the experiments were therefore applied as individual edits.

Original SHA-256 (also the values after restoration; compared with `Compare-Object`, no difference):

```
128e8185fdbf5542f2ad6da87dece2631f22c003e1736b9d5e05e310e61fc289  src\awre\api\middleware.py
027e8f4c50450533f013a25a7cb9aba91155c044e94e06606769b2dfd234f33c  src\awre\api\uploads.py
f6ae02831a1f873f911a196881cd422a6f283306a50b202420f3aee1accbd3c3  src\awre\api\routers\workflows.py
9ba0940b5b663208a4c855c4ff711c76d3f605e36ea55376b9ad92c6671a5223  src\awre\reviews\models.py
a35384d0048ee88a76725cf3b987b7ae22176ad069d7aeacdee5a23d3263efa9  src\awre\persistence\reviews.py
```

Baseline probe results before any mutation (for comparison): upload probe 1,500-byte file -> 413 `FILE_TOO_LARGE`, 30,000-byte file -> 413 `REQUEST_TOO_LARGE`; review probe stale version -> 409 `REVIEW_VERSION_CONFLICT`; failure probe unsupported document -> 422 `DEMO_DOCUMENT_NOT_SUPPORTED`.

### Experiment A: bypass upload-size enforcement

| Variant | Exact mutation | Pytest | Failed tests | Probe (per-file limit 1000, total body limit 18,384) |
| --- | --- | --- | --- | --- |
| A1 | `middleware.py`: `if declared is not None and declared > limit:` -> `if False:` and `if received > limit:` -> `if False:` | 5 failed, 180 passed, exit 1 | API-017, three API-018 tests, API-051 (demo's real-server oversize check) | 1,500-byte file -> 413 `FILE_TOO_LARGE`; 30,000-byte file -> **413 `FILE_TOO_LARGE`** (not `REQUEST_TOO_LARGE`); rows from the one valid submission only (1 execution, 9 events, 1 review item); no leftover upload directories |
| A2 | A1 plus `uploads.py`: `if len(data) > max_bytes:` -> `if False:` | 7 failed, 178 passed, exit 1 | `test_api_016_the_per_file_limit_is_exact` (DID NOT RAISE ApiError), API-016, API-017, three API-018 tests, API-051 | both oversize files still -> 413 `FILE_TOO_LARGE`; same rows; no leftover uploads |

Assertions that failed in A1 (observed): `assert (413, 'FILE_TOO_LARGE') == (413, 'REQUEST_TOO_LARGE')` in three tests, and `assert (422, 'REQUES...ATION_FAILED') == (413, 'REQUEST_TOO_LARGE')` for the non-upload body limit. In A2 additionally `assert {} == {'role': 'inv..._bytes': 1000}` (the per-file error details) and `DID NOT RAISE ApiError`.

**Redundant protections identified.** The system stayed safe (no oversize file was processed, nothing was stored) even with both API-level limits removed: the route reads at most `limit + 1` bytes of each file and the ingestion layer's own `max_file_bytes` check refuses the result. So three layers guard the same property: the body-limit middleware (bounds what is buffered and gives the early `REQUEST_TOO_LARGE`), the per-file check (specific error with the role) and the ingestion limit (last line). The tests detect the loss of the specified contract (code, details, early refusal); they cannot and do not claim that removing the first two exposed the system. The middleware is the only layer that limits how much is buffered before the handler runs; this experiment did not measure memory.

### Experiment B: bypass review-version checking

| Variant | Exact mutation | Pytest | Failed tests | Probe |
| --- | --- | --- | --- | --- |
| B1 | `reviews/models.py` `plan_decision`: `if expected_version != version:` -> `if False:` | 6 failed, 179 passed, exit 1 | REV-002, API-035 (HTTP), API-035 concurrent (HTTP), REV-005, API-035 concurrent (store), API-051 | ACK at v1 -> 200; **stale** `REQUEST_CORRECTION` at v1 -> **200 accepted**; `ACKNOWLEDGE` at v99 -> **200 accepted**; `review_states` = `('ACKNOWLEDGED', 4)`; `review_decisions` = v2 ACKNOWLEDGE OPEN->ACKNOWLEDGED, v3 REQUEST_CORRECTION ACKNOWLEDGED->CORRECTION_REQUESTED, v4 ACKNOWLEDGE CORRECTION_REQUESTED->ACKNOWLEDGED |
| B2 | B1 plus `persistence/reviews.py`: `if updated.rowcount != 1:` -> `if False:` | 6 failed, 179 passed, exit 1 | the same six | identical to B1 |
| B3 | `persistence/reviews.py` only: `if updated.rowcount != 1:` -> `if False:` (pure check intact); run on the three review test files | 64 passed, exit 0 | none | stale version -> 409 `REVIEW_VERSION_CONFLICT`; state `('ACKNOWLEDGED', 2)`, one decision |

Failed assertions observed in B1 include `assert 200 == 409` (`test_api_reads.py` stale-version test) and the concurrency test receiving `REVIEW_TRANSITION_INVALID` responses instead of five `REVIEW_VERSION_CONFLICT`.

**Redundant protections identified.** The `UPDATE ... WHERE review_item_id = ? AND version = ?` guard cannot fire while the pure check is present, because the row is read inside the `BEGIN IMMEDIATE` transaction; no test exercises it independently (B3). Likewise no test inserts a duplicate `(review_item_id, version)` to exercise the UNIQUE constraint. Both are kept as defence in depth and are documented as untested in isolation (ADR-020).

### Experiment C: HTTP success for a failed workflow

| Variant | Exact mutation | Pytest | Probe |
| --- | --- | --- | --- |
| C1 | `routers/workflows.py`: `if failure is not None: raise failure` replaced by returning a `SubmissionData` envelope with `"outcome": "READY_FOR_HUMAN_REVIEW"` | 18 failed, 167 passed, exit 1 (API-011, API-012, API-014 x5, offline-unknown-document, API-016, API-020, API-021, API-022, API-023, API-024, API-045, API-026, API-051) | unsupported document -> **HTTP 200 `READY_FOR_HUMAN_REVIEW`** while the tables held **0 rows** in all five data tables; binary and empty documents were still refused earlier by upload validation (415, 422) |

Representative failed assertions: `assert 200 == 409` (key conflict), `assert 200 == 503` (busy database), `KeyError: 'error'` (success body where an error was required), `assert (500, 'INTERNAL_ERROR') == (500, 'WORKFLOW_PROCESSING_FAILED')` (API-045).

Redundant protection check for C: `error_for_result` (the mapping table) and the `RoutingOutcome` sets used by the workflow are two separate definitions of which outcomes are failures. The mutation bypassed the router's use of the table, so it does not measure whether the sets are redundant with each other; that was not tested.

### Restoration and final regression

After the last experiment the five files were compared with the recorded hashes (identical), `if False` does not appear anywhere under `src`, `tests` or `scripts`, and the final full run (Part 3) was made afterwards: 1016 passed.

## Part 7: Local HTTP smoke test

Run twice, with the exact documented commands:

1. Manual (PowerShell): `$env:AWRE_API_DATABASE_PATH` pointed at a temporary file, the server started with `.\.venv\Scripts\python.exe -m awre.api`, then `GET /health` -> `{"status":"ok","mode":"offline","simulated":true,"provider":"offline-demo-simulated","schema_version":2,"live_provider_called":false}`; the README `curl.exe -X POST ... -H "Idempotency-Key: demo-001" -F contract=@... -F invoice=@...` -> HTTP 200 with `READY_FOR_HUMAN_REVIEW`; `GET /docs` -> 200; `GET /openapi.json` -> 200; `GET /api/v1/metrics` -> one execution. The server process was stopped and confirmed no longer running.
2. Automatic: Part B of `scripts/offline_api_demo.py` (below) starts its own server on a free loopback port.

## Part 8: Offline demonstration

`.\.venv\Scripts\python.exe scripts\offline_api_demo.py` -> exit code 0, "checks passed: 50 failed: 0", about 35 s.

| Scenario | Observed |
| --- | --- |
| 1 valid new invoice | 200, `READY_FOR_HUMAN_REVIEW`, review `OPEN` v1, approval and payment flags false |
| 2 genuine overbilling | 200, `BUSINESS_EXCEPTION`, `RULE-004:AMOUNT_OVERBILLED` |
| 3 wrong simulated AI extraction (INV-2090) | 200, `SOURCE_VERIFICATION_REQUIRED`, `invoice:EVIDENCE_CONTRADICTED`, nothing registered |
| 4 exact duplicate | 200, `DUPLICATE_BLOCKED`, no review item, 2 invoice records |
| 5 idempotent replay | 200, `IDEMPOTENT_REPLAY`, original execution id returned, stored executions unchanged (4) |
| 6 idempotency conflict | 409 `IDEMPOTENCY_KEY_CONFLICT`, stored executions unchanged |
| 7 review acknowledgement | 200, `ACKNOWLEDGED` v2 |
| 8 stale review version | 409 `REVIEW_VERSION_CONFLICT`, details `{expected_version: 1, current_version: 2, current_state: ACKNOWLEDGED}`, state unchanged |
| 9 persistent history after restart | new application, same file: four stored outcomes in order, review `ACKNOWLEDGED` v2, one decision, counts (4 executions, 2 invoices, 3 reviews, 1 decision) |
| B1 real server | health 200, Swagger UI 200, OpenAPI lists the workflow path, submission 200, replay 200, missing key 422 `IDEMPOTENCY_KEY_REQUIRED`, oversize upload (200,000-byte file against a 65,536-byte limit) **413 `REQUEST_TOO_LARGE`** with nothing stored, decision 200, stale decision 409, metrics (1 execution, 1 decision); server stopped, port closed |
| B2 restart | history, review state and replay survive a restart of the real server; both servers stopped, ports closed |

API-051 runs the script as a subprocess with `TEMP` redirected, and asserts exit code 0, "failed: 0", the nine scenario headings in order, one server start, both stop confirmations, and that the temporary directory is empty afterwards.

## Part 9: Security and repository checks

| Check | Result |
| --- | --- |
| `.env` ignored and untracked | `git check-ignore -v .env` -> `.gitignore:2:.env`; `git ls-files .env` empty. The file's contents were never read. |
| Secret patterns in changed and untracked files | no API-key-like strings; the only matches for `GEMINI_API_KEY` are existing variable names in `src/awre/config.py` |
| Private email | only the repository-local noreply identity (`291901485+kotb93021@users.noreply.github.com`); no other address found in changed or untracked files |
| Database, upload or runtime artifacts | none tracked or untracked; `runtime/` does not exist; only `.env` appears among ignored non-cache files |
| UTF-8 BOM | none in changed or untracked files |
| Mutations remaining | none (hash comparison and `rg "if False"`) |
| Live API requests | none; the Gemini mode of the API was never started with live configuration |
| Static analysis | **NOT RUN.** `ruff` and `mypy` are not installed in this environment. No claim of lint or type cleanliness is made. |

## Part 10: Known limitations

- Local, unauthenticated demo API. No authentication, TLS, rate limiting or CORS configuration. Not a production deployment.
- The default provider is a labeled replay of five bundled synthetic documents (TXT only for the offline catalog). It says nothing about extraction accuracy.
- Gemini mode through the API was implemented and its start-up validation tested, but it was never run against the live provider.
- The persisted `source_filename` is the generated name. The client's filename is returned in the submission response and is not stored. Provider mode is not stored with a workflow.
- Review decisions have no reviewer identity; the actor is fixed. There is no assignment, notification or UI, and `CLOSE_CASE` approves nothing.
- Metrics are counts of persisted rows only; replays, rejected requests, failures, provider calls and latencies are not recorded.
- The engine is idempotent but not exactly-once: concurrent identical requests can each call the provider before the first commit (unchanged from Day 003 Task 001). A client that loses a response retries with the same key.
- The redundant layers named in Part 6 (the `UPDATE ... WHERE version` guard, the UNIQUE constraint, the ingestion size limit behind the API limits) are not independently tested.
- The commit and publication result is reported in the final report of the task, not in this file, because it happens after this file is written.
