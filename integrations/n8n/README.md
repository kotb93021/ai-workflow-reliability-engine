# AWRE n8n integration (local prototype)

This folder holds the isolated n8n workflow that receives two documents, calls the AWRE REST API, and returns a routed automation response. **AWRE remains the only decision engine.** n8n checks request structure, forwards the files, checks the structure of the reply, and names the next action. It does not compare amounts, detect duplicates, decide idempotency, or manage review items.

This is a **local, unauthenticated, offline prototype**. It is not production-ready. Anything that can reach `127.0.0.1:5678` can submit documents. Do not expose it, do not put it behind a public tunnel, and do not treat a routed result as a financial approval. `financial_approval` and `payment_action` are always `false`.

Decisions: [ADR-021](../../docs/decisions/ADR-021-external-automation-boundaries.md), [ADR-022](../../docs/decisions/ADR-022-webhook-and-retry-semantics.md), [ADR-023](../../docs/decisions/ADR-023-non-destructive-runtime-updates.md), [ADR-024](../../docs/decisions/ADR-024-persistent-execution-provenance.md). Verification records: [day-003-task-003.md](../../docs/verification/day-003-task-003.md), [day-004-task-001.md](../../docs/verification/day-004-task-001.md).

## What runs

```mermaid
flowchart LR
    Caller[Local caller] -->|POST multipart + Idempotency-Key| Hook[n8n webhook 127.0.0.1:5678]
    Hook --> Gate[Validate Incoming Request]
    Gate -->|invalid| Reject[Request Rejected At Gateway]
    Gate -->|valid| Forward[HTTP Request POST 127.0.0.1:8000/api/v1/workflows]
    Forward --> Norm[Normalize AWRE Response]
    Norm --> Switch[Route by AWRE Outcome]
    Switch --> Branch[One Set node per route]
    Reject --> Build[Build Automation Response]
    Branch --> Build
    Build --> Reply[Respond to Webhook]
    Forward --> AWRE[AWRE API offline simulated]
    AWRE --> DB[(SQLite)]
```

Workflow graph:

```mermaid
flowchart TB
    W[Webhook] --> V[Validate Incoming Request]
    V --> Q{Request Valid?}
    Q -->|no| G[Request Rejected At Gateway]
    Q -->|yes| F[Forward Documents to AWRE]
    F --> N[Normalize AWRE Response]
    N --> S[Route by AWRE Outcome]
    S --> R1[Human Review Required]
    S --> R2[Source Verification Required]
    S --> R3[Business Exception Review]
    S --> R4[Stop Duplicate Processing]
    S --> R5[Duplicate Conflict Review]
    S --> R6[Reference Original Result]
    S --> R7[Request Conflict]
    S --> R8[Safe Retry Instruction]
    S --> R9[Operator Intervention]
    S --> R10[Request Rejected By AWRE]
    S --> R11[Failed Closed]
    S --> RF[Unrecognized Route Failed Closed]
    G --> B[Build Automation Response]
    R1 --> B
    R2 --> B
    R3 --> B
    R4 --> B
    R5 --> B
    R6 --> B
    R7 --> B
    R8 --> B
    R9 --> B
    R10 --> B
    R11 --> B
    RF --> B
    B --> P[Respond to Webhook]
```

The committed artifact is `workflows/awre-document-processing.json`. It was exported from a real n8n instance and sanitized. It contains no credentials, no account data and no execution data. `active` is `false` in the file; activation is the separate `publish:workflow` step below.

## One-time install (Windows, no administrator rights)

From the repository root, with the project virtual environment already created and `pip install -e ".[api,dev]"` already done:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_local_n8n.ps1
```

The script downloads the official Node.js `v24.24.0` Windows zip from nodejs.org, checks its SHA-256 against `SHASUMS256.txt`, extracts it under `runtime\n8n\node`, and installs `n8n@2.50.16` into `runtime\n8n\app`. Nothing is installed globally. `runtime\` is git-ignored. The install contacts nodejs.org and registry.npmjs.org. It creates no account and uses no paid service.

Pinned versions: Node.js `v24.24.0`, npm `11.21.3`, n8n `2.50.16`. The n8n process logs that the npm package is deprecated since v3 and that this 2.x line only receives security fixes. Official install documentation says n8n 3.0 and later is not published to npm, and the npm package stays on the last 2.x release. This repository stays on 2.50.16. It does not upgrade to n8n 3 in this task. The same log also warns that internal task-runner mode is deprecated.

## Start, status, stop

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -Action status
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -Action stop
```

`start` checks the dependencies, starts AWRE in offline simulated mode, starts the isolated n8n, imports and publishes the workflow, waits until both are ready, and prints:

| Service | URL |
| --- | --- |
| AWRE dashboard | `http://127.0.0.1:8000/dashboard` |
| AWRE health | `http://127.0.0.1:8000/health` |
| AWRE Swagger UI | `http://127.0.0.1:8000/docs` |
| n8n editor | `http://127.0.0.1:5678` |
| Webhook (POST) | `http://127.0.0.1:5678/webhook/awre-submit` |

Dashboard-only start, without n8n:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -AwreOnly
```

A repeated start of a recorded healthy stack reports that the services are already running. Dashboard submissions call FastAPI directly. External callers use the webhook, which then calls FastAPI.

Both processes bind to `127.0.0.1`. An occupied port is an error. The launcher stops only the process ids it recorded in `runtime\n8n\stack\pids.json`. It does not kill processes by name. Child processes receive a minimal environment: no Gemini key, and the owner's `.env` is not read. AWRE is pointed at a non-existent env-file path.

A workflow update does not delete the isolated n8n data folder. The launcher imports the workflow, unpublishes it, publishes the current draft, checks the published export, starts n8n, and writes the hash marker only after the webhook is registered. The local owner account and unrelated workflows stay in that folder. A failed import or publication restores the local backup when one was taken. Do not point this launcher at a personal n8n installation.

An alternate AWRE port rewrites only the imported local copy, and only for `127.0.0.1`. A webhook caller cannot choose the destination. The launcher stops a recorded process only when its pid, creation time and command line still match.

### Editor owner account

The webhook works with no owner account. The editor asks for a local owner on the first visit. Create that account yourself in the browser if you want to open the editor. The account lives only in `runtime\n8n\stack` and is never committed. This repository does not store the password. A setup form that is already open after n8n has stopped shows `Can't connect to n8n`; start the stack, then reload `http://127.0.0.1:5678`.

## Manual import and publish

n8n must be stopped, because the CLI and the server share one SQLite file. These are the commands the launcher runs. `N8N_USER_FOLDER` must be the isolated folder, not a personal profile:

```powershell
$env:N8N_USER_FOLDER = "$PWD\runtime\n8n\stack\n8n-data"
.\runtime\n8n\node\node.exe .\runtime\n8n\app\node_modules\n8n\bin\n8n import:workflow --input=integrations\n8n\workflows\awre-document-processing.json
.\runtime\n8n\node\node.exe .\runtime\n8n\app\node_modules\n8n\bin\n8n list:workflow
.\runtime\n8n\node\node.exe .\runtime\n8n\app\node_modules\n8n\bin\n8n publish:workflow --id=<id printed by list:workflow>
```

`--activeState=fromJson` is rejected outside queue mode. In this single-process setup the supported activation is `unpublish:workflow` followed by `publish:workflow`. Import updates the draft. Publication is what makes the webhook serve the new version. The data folder is not recreated.

To re-export from a running isolated instance after it has been stopped:

```powershell
.\.venv\Scripts\python.exe integrations\n8n\export_workflow.py --state-root runtime\n8n\export-state
```

The sanitizer drops timestamps, version ids, sharing and project data. It refuses to write a file if a node references credentials or if pinned execution data is present.

## Webhook

`POST /webhook/awre-submit`

- `multipart/form-data` with file parts `contract` and `invoice`
- header `Idempotency-Key`: 1 to 128 characters from `A-Z a-z 0-9 . _ : -`
- no other file part and no text field

PowerShell, using `curl.exe`:

```powershell
curl.exe -s -D - -X POST "http://127.0.0.1:5678/webhook/awre-submit" `
  -H "Idempotency-Key: demo-001" `
  -F "contract=@samples/contracts/valid-contract-001.txt" `
  -F "invoice=@samples/invoices/matching-invoice-001.txt"
```

The same request with `Invoke-RestMethod` is awkward for multipart uploads on Windows PowerShell 5.1; `curl.exe` is the documented client.

A successful new invoice returns HTTP 200 and a body whose `automation_status` is `HUMAN_REVIEW_REQUIRED` and whose `awre.outcome` is `READY_FOR_HUMAN_REVIEW`. That is a recommendation for a person. It is not an approval.

Repeating the identical request with the same key returns `REPLAY_OF_STORED_RESULT` and `result_origin` `STORED_RESULT_REPLAY`. A replay is a stored result, not a fresh execution. The response separates `current_server_provider_mode` from `execution_provenance`. A record stored before provenance support returns `NOT_RECORDED`. The current server mode is not used to fill that gap.

## Routing

| AWRE result | `automation_status` | HTTP |
| --- | --- | --- |
| 200 `READY_FOR_HUMAN_REVIEW` | `HUMAN_REVIEW_REQUIRED` | 200 |
| 200 `SOURCE_VERIFICATION_REQUIRED` | `SOURCE_VERIFICATION_REQUIRED` | 200 |
| 200 `BUSINESS_EXCEPTION` | `BUSINESS_EXCEPTION_REVIEW_REQUIRED` | 200 |
| 200 `DUPLICATE_BLOCKED` | `DUPLICATE_PROCESSING_STOPPED` | 200 |
| 200 `DUPLICATE_CONFLICT` | `DUPLICATE_CONFLICT_REVIEW_REQUIRED` | 200 |
| 200 `IDEMPOTENT_REPLAY` | `REPLAY_OF_STORED_RESULT` | 200 |
| 409 `IDEMPOTENCY_KEY_CONFLICT` | `REQUEST_CONFLICT` | 409 |
| retryable 503, or no backend response | `RETRY_SAFELY_WITH_SAME_KEY` | 503 |
| AWRE 400, 413, 415, 422 | `REQUEST_REJECTED` | AWRE's status |
| other non-retryable backend error | `OPERATOR_INTERVENTION_REQUIRED` | 502 |
| rejected before any backend call | `REQUEST_REJECTED_AT_GATEWAY` | 400, 413 or 422 |
| reply fails the structural checks | `FAILED_CLOSED_INVALID_BACKEND_RESPONSE` | 502 |

HTTP 200 from the automation means AWRE reached a stored conclusion and the workflow routed it. A `BUSINESS_EXCEPTION` is HTTP 200 and is **not** sent to the human-review branch.

Gateway codes: `IDEMPOTENCY_KEY_REQUIRED` and `IDEMPOTENCY_KEY_INVALID` (422), `MISSING_DOCUMENT` (422), `UNEXPECTED_INPUT` (400), `FILE_TOO_LARGE` and `REQUEST_TOO_LARGE` (413). A gateway size rejection is not retryable. Submitted extra values are not echoed.

## Retry

n8n does not retry the AWRE call. The HTTP Request node has `retryOnFail` false and a 30 second timeout. The workflow execution timeout is 90 seconds.

When a retry is safe, the response says to repeat the identical request: the same `Idempotency-Key`, the same contract bytes and the same invoice bytes. `new_key_allowed` is `false`. Never generate a new key after a timeout or an uncertain commit. An authentication or configuration failure is not retryable.

## Limits

AWRE remains authoritative: 1 MiB per file by default, and a total body limit of twice that plus 16 KiB. The launcher sets `N8N_FORMDATA_FILE_SIZE_MAX=2` and `N8N_PAYLOAD_SIZE_MAX=3`, in MiB. Official n8n documentation describes both variables as MiB limits. In this pinned version, formidable sets the total file-byte limit to the same value as the per-file limit.

Observed with this pinned n8n, and not assumed beyond the observation:

- A file one byte over 1 MiB is rejected by the workflow with HTTP 413 `FILE_TOO_LARGE` and no retry. The check uses the bytes received, not `Content-Length`.
- Two 1.5 MB files exceed the observed 2 MiB total file-byte bound. n8n answered with its own HTTP 413, `The submitted form data exceeds the allowed size.`
- Two 1 MiB files with a long filename made a body larger than AWRE's total limit. The workflow rejected that confirmed lower bound with HTTP 413 `REQUEST_TOO_LARGE` and no retry.
- A 5 MiB part is refused by n8n itself with HTTP 413 in n8n's own response format. This does **not** show that n8n refuses the body before parsing it.
- A `Content-Length` of 12 with a larger body reset the connection. The client received no HTTP response. That failure is not given a size diagnosis.
- If the connection fails and the cause is unknown, the workflow still reports `BACKEND_UNAVAILABLE`. It does not invent a size rejection.

## Tests

The default suite does not need n8n:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The real n8n runtime suite is a separate command and needs the pinned install:

```powershell
.\.venv\Scripts\python.exe -m pytest -m n8n_runtime
```

Offline demonstration, labeled SIMULATED:

```powershell
.\.venv\Scripts\python.exe scripts\offline_n8n_demo.py
```

## Security limitations

- The webhook has no authentication and no TLS.
- The editor owner account is local to the isolated runtime and is not a production identity system.
- Documents are untrusted data. The workflow does not execute their contents.
- No email, chat, payment or approval node is present. The response safety block is all false.
- Telemetry, version notifications, templates, the AI assistant and community packages are disabled for this instance. Command and filesystem nodes are excluded.
- Live Gemini is not used by this integration. Do not put an API key into the n8n process environment.
