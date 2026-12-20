# Day 003 Task 003 verification: n8n integration and external workflow automation

Environment: Windows 10.0.26300, PowerShell 5.1, CPython 3.12.10, virtual environment `.venv`. Every number below was observed in this task. Where a check was not run, it says so. All documents are synthetic. Extraction through the running stack is the labeled offline simulation. No live Gemini request was made. The owner's `.env` was not read. Both services were bound to `127.0.0.1`.

This record separates three kinds of evidence:

- **Static**: the exported JSON and the launcher scripts were inspected. That does not prove n8n executes the workflow.
- **Default pytest**: `.\.venv\Scripts\python.exe -m pytest`. The marker `n8n_runtime` is deselected, so this run does not need n8n.
- **Real n8n runtime**: `.\.venv\Scripts\python.exe -m pytest -m n8n_runtime`, plus the mutation script and the offline demo, which start the pinned n8n and call the production webhook.

A workflow that was only exported and not executed is not called verified. The runtime suite, the mutation control run and the demo all executed the imported workflow.

## Baseline

| Item | Observed |
| --- | --- |
| Starting commit | `1e1242b` (`Add local FastAPI backend and human review management (Day 003 Task 002)`). Local `main` and `origin/main` were equal at the start of the task. |
| Baseline suite | 1016 passed (recorded at the end of Day 003 Task 002) |
| This task's default suite | **1035 passed, 99 deselected**, exit code 0, 54.19 s |
| Default suite repeated after the documentation edits | **1035 passed, 99 deselected**, exit code 0, 53.75 s |
| This task's n8n runtime suite | **99 passed, 1035 deselected**, exit code 0, 385.60 s |

1035 = 1016 + 19 static tests in `tests/unit/test_n8n_static.py`. The 99 deselected tests are the runtime suite. `ruff` and `mypy` are not installed. Static analysis was **NOT RUN**.

## Installation actually used

| Component | Observed |
| --- | --- |
| Install method | `scripts/install_local_n8n.ps1`: portable Node.js zip, SHA-256 checked against nodejs.org, local npm install. No global install, no administrator rights, no Docker. |
| Node.js | `v24.24.0` |
| npm | `11.21.3` |
| n8n | `2.50.16` |
| Runtime directory | git-ignored `runtime/n8n` |

The n8n process printed that the 2.x npm package is deprecated and that this line receives security fixes only. The Python task runner was unavailable (`Python 3 is missing`); the JavaScript runner registered. Neither warning stopped the workflow.

Activation in this single-process install is `import:workflow` followed by `publish:workflow --id=...`. `--activeState=fromJson` was rejected outside queue mode. Re-importing an existing workflow id did not refresh the published version, so a changed workflow file recreates the isolated data folder.

## Exported workflow

File: `integrations/n8n/workflows/awre-document-processing.json`.

SHA-256 observed before and after the mutation experiments, and again after the final runtime suite: `751b5b931040aebb9c7c3736ed6e1ec6dbc71d157a6ceea0e22625cbf7056b8e`.

21 nodes. Node types present: `webhook`, `code`, `if`, `httpRequest`, `switch`, `set`, `respondToWebhook`. Three Code nodes: `Validate Incoming Request`, `Normalize AWRE Response`, `Build Automation Response`. One outbound call, a literal URL `http://127.0.0.1:8000/api/v1/workflows`, timeout 30000 ms, `retryOnFail` false, redirects not followed. `active` is false in the file; `pinData` is empty. No credentials.

A real editor screenshot of the imported, published workflow is `docs/assets/n8n-awre-workflow-editor.png`. The canvas is only partly in view. The avatar shows the local owner initials of the isolated instance. The screenshot is evidence that the editor displayed the published workflow. It is not evidence of routing.

## Static checks

`tests/unit/test_n8n_static.py`: 19 tests, included in the default suite. They cover N8N-001, N8N-002, N8N-003 and the static half of N8N-027, the sanitizer allow-list, refusal of credentials and pinned data, clean child environments, occupied-port refusal, the data-folder boundary, gitignore entries, and forbidden operations in the two PowerShell scripts.

These checks do not execute n8n.

## Real n8n runtime results

Command: `.\.venv\Scripts\python.exe -m pytest -m n8n_runtime --tb=line`

Result: 99 passed, 1035 deselected, exit code 0, 385.60 s.

The suite starts the pinned n8n, imports the workflow (or a mutated copy when `AWRE_N8N_WORKFLOW` is set), and posts to `/webhook/awre-submit`. Database expectations are read through a separate read-only SQLite connection. Covered identifiers: N8N-004 through N8N-028, including the runtime half of N8N-027.

Observed behaviors that the tests pin, and that the documentation must not overstate:

- Document bytes, including every byte value from 0x00 to 0xFF, survive the hop through n8n (N8N-005). The content hashes stored by AWRE equal the hashes of the bytes that were sent.
- The `Idempotency-Key` stored by AWRE equals the key that was sent (N8N-006).
- An HTTP 200 `BUSINESS_EXCEPTION` is routed to `BUSINESS_EXCEPTION`, not `HUMAN_REVIEW` (N8N-008).
- A replay is labeled `STORED_RESULT_REPLAY` and references the original execution (N8N-012).
- A missing document, an extra part, and text fields for a URL, a path, a provider override, an API key, a payment instruction or an approval instruction are rejected with no backend request (N8N-015).
- A file one byte over AWRE's 1 MiB per-file limit is refused by AWRE with `FILE_TOO_LARGE` (N8N-017).
- A 5 MiB part is refused by n8n itself with HTTP 413 in n8n's own format, and the stub backend receives nothing. The test does **not** claim that n8n enforces this before parsing.
- A body over AWRE's total limit and under n8n's bound is refused. Depending on timing, n8n sees either AWRE's 413 or a closed connection reported as `BACKEND_UNAVAILABLE`. Both were allowed by the test. Neither stored a row or returned a success.
- An unavailable backend, a dropped connection and a 36 second backend delay each produce one backend request and `RETRY_SAFELY_WITH_SAME_KEY` (N8N-018). The timeout test is the slow case in the suite.
- An uncertain commit returns retry guidance with `outcome_uncertain` true. Repeating the same key and bytes returns the stored result, with one workflow row, one invoice record and one review item (N8N-020).
- Unknown outcomes, including `APPROVED` and `PAID`, fail closed (N8N-021). Approval flags that are not exactly `false` fail closed (N8N-022).
- The same request sequence through n8n and straight to AWRE leaves the same database picture and the same provider-call count (N8N-023).
- Listening sockets observed by the tests are on `127.0.0.1` only (N8N-025).
- No review decision is recorded, and both approval flags stay false (N8N-026).
- n8n's own `execution_entity` table contains a successful execution after the sanitized artifact is imported, published and called (N8N-028).

## Mutation experiments

Command: `.\.venv\Scripts\python.exe scripts\n8n_mutation_experiments.py --evidence docs\verification\evidence\n8n-mutation-experiments.json`

The script copies the workflow, changes one thing, runs the runtime suite against the copy, drives one short scenario by hand, and compares the committed file's SHA-256 before and after. The committed workflow was not edited. Claims below are limited to these four experiments.

The script's standard output was block-buffered by the redirect used to start it. The results below are taken from that output after the process finished, and from `docs/verification/evidence/n8n-mutation-experiments.json`. The script process exit code was not captured separately. The printed result was `RESULT: every mutation was detected`.

| Run | Pytest exit | Result |
| --- | --- | --- |
| Control, unmodified workflow | 0 | 99 of 99 passed |
| A. Every HTTP 200 routed as `READY_FOR_HUMAN_REVIEW` | 1 | 7 failed |
| B. A new idempotency key on every submission | 1 | 16 failed |
| C. An unknown outcome treated as success | 1 | 8 failed |
| D. The approval-flag check removed | 1 | 6 failed |

Workflow SHA-256 before and after: `751b5b931040aebb9c7c3736ed6e1ec6dbc71d157a6ceea0e22625cbf7056b8e`. Unchanged: true.

### Experiment A

Mutation: in `Normalize AWRE Response`, `return make(d.outcome, status, {` became `return make('READY_FOR_HUMAN_REVIEW', status, {`.

Failed tests: N8N-008, N8N-009, N8N-010, N8N-011, N8N-012, plus N8N-019 (busy database, whose later success was a business exception and was routed to `HUMAN_REVIEW`) and N8N-028. N8N-028 failed with `subprocess.TimeoutExpired` on `n8n list:workflow` after 180 seconds. That timeout is not evidence about routing. The same test passed in the control run and in the final runtime suite.

Hand observation: a business-exception request returned HTTP 200, branch `HUMAN_REVIEW`, outcome `BUSINESS_EXCEPTION`. A misread-invoice request returned HTTP 200, branch `HUMAN_REVIEW`, outcome `SOURCE_VERIFICATION_REQUIRED`. The database rows were `BUSINESS_EXCEPTION` and `SOURCE_VERIFICATION_REQUIRED`. AWRE stored the correct outcomes. Only the automation's routing was wrong.

### Experiment B

Mutation: the forwarded header became `={{ $json.idempotencyKey + '-' + $now.toMillis() }}`.

Failed tests: N8N-004, N8N-005, the five N8N-006 cases, the stored-key test, N8N-012, N8N-013, N8N-014, both N8N-019 provider-failure cases, N8N-020, N8N-023 and N8N-024. N8N-006 observed keys such as `n8n-006-1797778812366` where `n8n-006` was required. N8N-012 observed `DUPLICATE_BLOCKED` where `IDEMPOTENT_REPLAY` was required. N8N-013 observed HTTP 200 where 409 was required.

Hand observation: the first submission of key `obs-b` returned `READY_FOR_HUMAN_REVIEW`. The second submission of the same caller key returned `DUPLICATE_BLOCKED`. Stored keys were two different values, `obs-b-1797779226683` and `obs-b-1797779227956`. Stored outcomes were `READY_FOR_HUMAN_REVIEW` and `DUPLICATE_BLOCKED`. Invoice records: 1. Review items: 1.

The safeguard that stopped a second invoice record was AWRE's duplicate detection, using the content hash and the business identity. AWRE's idempotent replay did not protect this case, because each submission carried a different key.

### Experiment C

Mutation: an unknown outcome returned `READY_FOR_HUMAN_REVIEW` instead of `UNKNOWN_OUTCOME`.

Failed tests: the seven N8N-021 unknown-outcome cases and the missing-outcome case. Each observed `automation_status` `HUMAN_REVIEW_REQUIRED`.

Hand observation: a stub reply whose outcome was `APPROVED` returned HTTP 200, branch `HUMAN_REVIEW`, outcome `APPROVED`. No AWRE safeguard is involved. The stub is the only source of that outcome. The unmodified workflow's fail-closed check is the protection that this mutation removed.

### Experiment D

Mutation: the line requiring `financial_approval` and `payment_action` to be exactly `false` was removed.

Failed tests: the six N8N-022 cases `approval_true`, `payment_true`, `approval_missing`, `payment_missing`, `approval_string` and `approval_zero`.

Hand observation: a stub reply with `financial_approval` true returned HTTP 200, branch `HUMAN_REVIEW`, outcome `READY_FOR_HUMAN_REVIEW`. AWRE itself never sends a true approval flag; the database checks force both stored flags to 0. The workflow check is a second line of defence against a faulty or substituted backend.

## Offline demonstration

Command: `.\.venv\Scripts\python.exe scripts\offline_n8n_demo.py --evidence docs\verification\evidence\n8n-demo-run.json`

Exit code 0. Checks passed: 78. Failed: 0. Captured output: `docs/verification/evidence/n8n-offline-demo-output.txt`.

The demo started a real AWRE process and a real n8n process, both on loopback, executed the exported workflow, and stopped every process it started. The temporary database was removed. Ports 8000 and 5678 were free afterwards.

| Scenario | Observed |
| --- | --- |
| 1 valid pair | HTTP 200, `READY_FOR_HUMAN_REVIEW`, branch `HUMAN_REVIEW`, counts 1/1/1 |
| 2 overbilled invoice | HTTP 200, `BUSINESS_EXCEPTION`, branch `BUSINESS_EXCEPTION`, not the normal branch |
| 3 misread total | HTTP 200, `SOURCE_VERIFICATION_REQUIRED`, nothing newly registered |
| 4 exact duplicate | HTTP 200, `DUPLICATE_BLOCKED`, branch `DUPLICATE_STOP`, no new review item |
| 5 conflicting duplicate | HTTP 200, `DUPLICATE_CONFLICT`, branch `DUPLICATE_CONFLICT` |
| 6 replay of scenario 1 | HTTP 200, `IDEMPOTENT_REPLAY`, `STORED_RESULT_REPLAY`, no row change, same review item and original execution |
| 7 changed invoice under the same key | HTTP 409, `IDEMPOTENCY_CONFLICT`, no row change |
| 8 AWRE stopped | HTTP 503, `BACKEND_UNAVAILABLE`, branch `SAFE_RETRY`, same-key instruction, `new_key_allowed` false |
| 9 same key and bytes after AWRE restart | HTTP 200, `SOURCE_VERIFICATION_REQUIRED`, exactly one row for that key |
| 10 restart and read history | SQL counts 2 invoices, 6 workflows, 5 review items; API listed 6 workflows and 5 reviews; every review `OPEN`; 0 decisions |

n8n's own execution table held 9 records, all `success`. Every response checked had approval and payment flags false. The banner states that the run is simulated.

## Independent database verification

The demo and the runtime tests read AWRE's SQLite file with a separate read-only connection. The demo's final counts, written as literals in the script, matched: registry 2, workflows 6, reviews 5. Review decisions were 0. The mutation B observation read the stored keys and outcomes the same way.

## Security checks performed before this file was written

| Check | Result |
| --- | --- |
| `.env` | Not read. Ignore and tracking status are rechecked at publication time. |
| Mutation evidence | No `C:\Users` path, no `AIza` string, no `GEMINI` string, no password, no bearer token. |
| Demo evidence | The only `.env` mention is the banner sentence "no .env". |
| Exported workflow | Static test N8N-003. SHA-256 unchanged after the mutations. |
| Live Gemini | NOT RUN |
| Static analysis | NOT RUN |

## Known limitations

- The webhook is unauthenticated and has no TLS. This is a local prototype, not a production deployment.
- An oversized total body can be reported as `BACKEND_UNAVAILABLE` when AWRE closes the connection before n8n finishes sending. The retry guidance is then unhelpful. Nothing is stored.
- AWRE does not persist provider mode with historical records. The automation response says `NOT_RECORDED` rather than inventing a historical mode.
- Stopping n8n by terminating the process can log `Last session crashed` on the next start. That message was observed during development. It does not by itself mean the workflow failed.
- The n8n 2.x npm package is deprecated.
- The editor owner account is created by a person in the browser. It is stored only in the isolated runtime directory.
- A changed workflow file recreates that directory, which removes the local owner account.
- Lint and type checks were not run. Live Gemini was not run.
- The commit and publication result is reported in the final report of the task, because it happens after this file is written.
