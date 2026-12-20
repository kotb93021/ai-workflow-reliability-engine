# Day 004 Task 001 verification: system hardening and reliability fixes

Environment: Windows 10.0.26300, PowerShell, CPython 3.12.10, virtual environment `.venv`. Every number below was observed in this task. Where a check was not run, it says so. Documents are synthetic. Extraction through the running stack is the labeled offline simulation. No live Gemini request was made. The owner's `.env` was not read. Services were bound to `127.0.0.1`.

## Baseline

| Item | Observed |
| --- | --- |
| Starting commit | `842c1bc300afe667a1c86cd3c87ebd4e11585432`. After `git fetch`, local `HEAD` and `origin/main` were equal. |
| Default suite before Day 004 implementation | `1035 passed, 99 deselected`, exit code 0, 55.32 s |
| Day 003 publication gate | D3-020 closed against `842c1bc`. D3-021 and D3-022 remain NOT RUN. |
| Local stack at the start of the continuation | AWRE and n8n were listening on loopback. Recorded processes were identified from their command lines and then stopped with the launcher. Unrelated processes were not stopped. |

An earlier default-suite command in this session was aborted after about 1.5 s and printed no test result. It is not a baseline result.

## Final suites

| Command | Observed |
| --- | --- |
| `.\.venv\Scripts\python.exe -m pytest` | `1049 passed, 105 deselected`, exit code 0, 74.86 s |
| `.\.venv\Scripts\python.exe -m pytest -m n8n_runtime --tb=line` | `105 passed, 1049 deselected`, exit code 0, 1117.75 s |
| `.\.venv\Scripts\python.exe scripts\offline_n8n_demo.py --evidence docs\verification\evidence\day-004-n8n-demo-run.json` | exit code 0, 78 checks passed, 0 failed |

A background start of the runtime suite in the publication pass printed no test result and was aborted after 1.09 s. That abort is not a suite result. The later foreground runtime command above is the suite result. An earlier reliability rerun after the owner assertion was tightened printed 5 passing tests and was then aborted. That abort is also not a suite result.

`ruff` and `mypy` were not run.

## Non-destructive workflow update

Supported commands on the pinned n8n 2.50.16 CLI, matching the official Server CLI documentation: `import:workflow`, `unpublish:workflow`, `publish:workflow`, and `export:workflow --published`.

The sanitized export SHA-256 after the final re-export was `bcd753766dd3d4c3d65ba3faf14c954388533950699e7acf02c23fb08bf515b9`.

On a temporary instance, REL-001 through REL-007 kept the synthetic owner email `rel-owner@example.invalid` and the unrelated workflow `Unrelated Reliability Workflow`. The updated published message `UPDATED-PUBLISHED-MESSAGE` was served. A later read-only query of that temporary database found the synthetic owner row and both workflow names.

A failed import left the previous marker and the previous published workflow. A failed publication, caused by a second webhook on the same path, raised `publish:workflow failed` with `There is a conflict with one of the webhooks.` The marker was unchanged, and the previous workflow then returned HTTP 200 `HUMAN_REVIEW`.

A stale marker of 64 zero characters was replaced after a successful start. An update flag left in place was cleared by the next successful start, and the synthetic owner remained.

## Upload limits

Observed with `N8N_PAYLOAD_SIZE_MAX=3` and `N8N_FORMDATA_FILE_SIZE_MAX=2`:

- A file of 1,048,577 bytes was rejected by the workflow with HTTP 413 `FILE_TOO_LARGE` and `retry: null`.
- Two 1.5 MB files were rejected with HTTP 413. The body was n8n's own `The submitted form data exceeds the allowed size.` when the automation envelope was absent. The response text did not contain `BACKEND_UNAVAILABLE`.
- Two 1 MiB files with ordinary names reached AWRE. The body of two such files with short names was 2,097,405 bytes, under AWRE's 2,113,536-byte total limit.
- Two 1 MiB files with a 20,000-character filename produced a body of 2,117,388 to 2,117,409 bytes. Before the gateway lower-bound check, n8n returned HTTP 503 `BACKEND_UNAVAILABLE` and `retry.allowed` true, and the provider call count stayed 0. After the check, the same shape of request returned HTTP 413 `REQUEST_TOO_LARGE` and `retry: null`.
- A chunked request with a 1,048,577-byte file returned the gateway 413. A chunked request with the normal sample files returned HTTP 200.
- A request with `Content-Length: 12` and a larger body reset the connection. The client received no HTTP response.
- Rejected oversized requests in the reliability test left 0 invoice, workflow and review rows.
- With AWRE stopped, the webhook returned HTTP 503 `BACKEND_UNAVAILABLE` and a retry.

AWRE's own limits were not relaxed. The API tests for a lying `Content-Length` and a chunked body remain in the default suite.

## Provenance and migration

Schema version is 3. Independent migration of a version 2 fixture printed checksums:

- version 1: `adc2db137bda5292c8cae7d02c3086da12357be4cd8bc647250b477b8edf6b88`
- version 2: `17d80a68a825cb6db41a10d7eed54cca0b2e053dd9d000356dacf71f1c99614d`
- version 3: `d331d42d80517af88780c098728e7e9e5bd6b8acf2501169edd3082492b7494d`

The version 2 fixture still had 3 workflow rows after initialization to version 3, and the result JSON was unchanged. That fixture was created by the current workflow code, so its JSON already contained provenance. The migration copied those recorded fields and left 6 provenance rows. It did not invent provenance from server settings.

A later independent repeat used a separate read-only SQLite connection. Independent SHA-256 of the migration statements printed the same three checksums. The version 2 fixture again migrated to version 3 with 3 workflow rows, unchanged JSON, and 6 copied provenance rows. Those provenance rows and the provenance fields in the JSON were then removed, which is the shape of a historical row. Reopening the ledger returned `NOT_RECORDED` for the contract and the invoice of `v1-a`, `v1-b` and `v1-c`. A stored API result whose provenance rows and JSON fields were removed likewise reopened as `NOT_RECORDED`. The detail response did not include a current `provider_mode` field.

A fault before commit left 0 workflow rows, 0 provenance rows and 0 invoice records. The independent repeat printed outcome `RETRYABLE_FAILURE` and the same three zero counts. A successful harness commit stored contract and invoice provenance with provider `mock-switchable`, mode `mock`, simulated `true`, and `successful_live_execution` 0.

## Mutations

Details are in `docs/verification/evidence/day-004-mutation-experiments.json`.

| Mutation | Exit code | Observed failure |
| --- | --- | --- |
| A: delete the n8n data directory on workflow update | 1 | Unrelated workflow missing. Independent check: synthetic owner rows went from 1 to 0. |
| B: forward a confirmed oversized body | 1 | HTTP 503 instead of 413. Independent check: `BACKEND_UNAVAILABLE`, retry allowed, 0 workflow rows. |
| C: fill historical provenance from the current simulated provider | 1 | `RECORDED` instead of `NOT_RECORDED`. |
| D: write provenance after finalization rollback | 1 | provenance count `2 == 0`. |

All four mutations were restored. The committed workflow again contains the `REQUEST_TOO_LARGE` rejection.

## Owner instance

The owner's n8n database was read without printing the email, password or other account fields.

| Check | Before the publication restart | After the publication restart |
| --- | --- | --- |
| User rows | 1 | 1 |
| User rows with a blank email | 0 | 0 |
| User id digest | unchanged | unchanged |
| Workflows | 1, `AWRE Document Processing` | 1, `AWRE Document Processing` |

The stack was stopped with `scripts/start_local_stack.ps1 -Action stop` so the runtime suite could bind port 8000. After the suites, `scripts/start_local_stack.ps1` exited 0. AWRE listened on `127.0.0.1:8000`. n8n listened on `127.0.0.1:5678`, and the task broker listened on `127.0.0.1:5679`. `GET /health` returned schema version 3, mode `offline`, simulated true, and `live_provider_called` false. The owner's AWRE database was already schema version 3 and held 3 workflow rows before the restart check.

One webhook call with the bundled sample contract and matching invoice, key `day004-publish-check`, returned HTTP 200. The owner's stack database already held that invoice, so the outcome was `DUPLICATE_PROCESSING_STOPPED` rather than a new human-review item. The same key was then replayed and returned `REPLAY_OF_STORED_RESULT`. The response provenance named `offline-demo-simulated`, execution mode `mock`, simulated true, and `successful_live_execution` false. The safety block set `financial_approval` and `payment_action` to false. This call shows the updated published workflow served a request. It is not a fresh first registration. After that call the owner's AWRE database held 4 workflow rows.

The earlier owner check in this task, key `day004-owner-check`, also returned HTTP 200 `DUPLICATE_PROCESSING_STOPPED` for the same reason.

The n8n log contained the npm deprecation warning: the package is deprecated since v3, and the 2.x line only receives security fixes. It also warned that internal task runner mode is deprecated, and that the Python task runner did not start because Python 3 was not found by that n8n process.

## Security checks

- `git check-ignore -v .env` matched `.gitignore:2:.env`.
- `git ls-files .env`, `git ls-files runtime`, and `git ls-files -- "*.db" "*.sqlite" "*.log"` printed nothing.
- The Day 004 demo evidence file contained no `AIza`, `GEMINI`, `password` or `@` match. The same scan of the rewritten demo evidence after the final demo run also found no match.
- `.env` was not read.
- No live Gemini request was made.
- Static analysis was not run.

## Remaining limits

- A short declared `Content-Length` can reset the connection before the workflow answers.
- n8n's own 413 for an oversized form is not the automation envelope.
- The gateway lower bound depends on the file bytes and the filename n8n recorded.
- The webhook remains unauthenticated.
- The n8n 2.x npm package is deprecated. Official install documentation says n8n 3 and later is not published to npm, and the 2.x line stays on the last 2.x release. This task did not upgrade n8n.
