# ADR-019: API contract and error semantics

- Status: Accepted (local, unauthenticated demo API)
- Date: 2026-12-20
- Task: Day 003 Task 002
- Requirements: REQ-038 to REQ-044, REQ-047 to REQ-049
- Related: ADR-014, ADR-015, ADR-016, ADR-017, ADR-018

## Context

Days 001 to 003 Task 001 produced an engine that is safe to call from Python: it separates AI extraction, evidence verification, business rules, duplicate detection and routing, and it stores every terminal result atomically. An HTTP layer can destroy that discipline in several ordinary ways: a 200 that hides a failed workflow, a retry that creates a second record, an upload that fills memory or disk, an error body that prints a path or a key, or a framework default that answers before the application's own rules run.

This ADR fixes the contract of the HTTP layer so that the engine's guarantees are still visible to a caller.

## Decision

### 1. Structure

```mermaid
flowchart LR
    C[HTTP client] --> U[Uvicorn 127.0.0.1]
    U --> M[BodyLimitMiddleware<br/>counts real bytes]
    M --> R[Routers: health, workflows,<br/>invoices, reviews, metrics]
    R -->|upload| V[uploads.py<br/>type from bytes, safe names,<br/>per-request temp dir]
    R -->|run_in_threadpool| T[Worker thread]
    T --> S[PersistentStores<br/>opened, used and closed in this thread]
    S --> W[WorkflowService<br/>unchanged engine]
    S --> RS[SqliteReviewStore]
    S --> RD[SqliteReadRepository]
    W --> P[Provider<br/>offline-demo-simulated or Gemini by server config]
    S --> DB[(SQLite file<br/>schema v2)]
    R --> E[errors.py + outcomes.py<br/>stable codes, fail closed]
```

- `awre.api.create_app(settings, ...)` is an application factory. Settings are an immutable `ApiSettings` fixed at start; no request can change the mode, the provider or a limit. Tests inject a provider, a workflow factory or a store factory; production code uses the defaults.
- Handlers are `async` and call `run_in_threadpool`. The worker thread opens its own `PersistentStores`, uses them and closes them in that same thread (SQLite connections are per thread). The event loop is never blocked by a provider call or a write; a test with a gated provider proves a health check answers while a submission waits.
- The domain packages (`awre.workflows`, `awre.business`, `awre.deduplication`, `awre.persistence`, `awre.reviews`, ...) do not import FastAPI. The API package contains no SQL. Both are enforced by import-scanning tests (API-047).

### 2. Envelope

Success is `{"api_version": "v1", "data": ...}`; lists add `page` with `limit`, `offset`, `total`, `next_offset`. An error is `{"api_version": "v1", "error": {"code", "message", "retryable", "details"}}`, plus a `workflow` summary when a workflow ran but the result must not be presented as a success. Codes are stable strings; messages are for people and may change. No message contains a path, a key, a stack trace or SQL.

### 3. HTTP status is not the business decision

A completed workflow that found a problem is a **successful HTTP request**: `BUSINESS_EXCEPTION`, `SOURCE_VERIFICATION_REQUIRED`, `DUPLICATE_BLOCKED`, `DUPLICATE_CONFLICT` and `IDEMPOTENT_REPLAY` are all 200 with the outcome in `data.outcome`. A 200 therefore never means "the invoice is correct", and the API says so in its OpenAPI description. `READY_FOR_HUMAN_REVIEW` is not an approval and carries `financial_approval=false`, `payment_action=false`.

What is *not* a 200 is anything where the workflow did not reach a stored decision, or the request itself is wrong:

| Situation | HTTP | Code |
| --- | --- | --- |
| Same key, different request | 409 | `IDEMPOTENCY_KEY_CONFLICT` |
| Provider timeout / rate limit / unavailable | 503 | `PROVIDER_TIMEOUT`, `PROVIDER_RATE_LIMITED`, `PROVIDER_UNAVAILABLE` |
| Write lock not acquired | 503 | `DATABASE_BUSY` |
| Transaction rolled back | 503 | `TRANSACTION_ROLLED_BACK` |
| Commit outcome unknown | 503 | `COMMIT_OUTCOME_UNCERTAIN` |
| Unsupported / invalid document | 415 / 422 / 413 | `UNSUPPORTED_DOCUMENT_FORMAT`, `DOCUMENT_INVALID`, `DOCUMENT_EMPTY`, `FILE_TOO_LARGE`, ... |
| Provider rejects credentials / returns garbage | 502 | `PROVIDER_AUTHENTICATION_FAILED`, `PROVIDER_INVALID_RESPONSE` |
| Any outcome the table does not know | 500 | `WORKFLOW_PROCESSING_FAILED` |

The complete table is in `docs/requirements/requirements.md` ("API contract"). It is implemented as data in `awre.api.outcomes` and **fails closed**: an outcome with no entry becomes a 500, never a 200 (API-045, and mutation experiment C).

### 4. Idempotency over HTTP

`POST /api/v1/workflows` requires an `Idempotency-Key` header, validated by the engine's own `validate_idempotency_key` (never trimmed or normalized). The key is the engine's workflow idempotency key (ADR-016), so a replay returns the stored result with outcome `IDEMPOTENT_REPLAY` and makes no provider call, and a different request under the same key is a 409.

`RETRYABLE_FAILURE` results carry `details.retry_with_same_request = true` and an instruction. `COMMIT_OUTCOME_UNCERTAIN` is deliberate: the transaction may or may not have committed, so the API says neither "failed" nor "succeeded". It answers 503 and tells the caller to repeat the **same request with the same key**; the engine then either finds the committed row and replays it or executes once. API-024 verifies that the rows really were committed and that the retry replays.

### 5. Upload handling

- Total body limit: `2 x max_file_bytes + 16 KiB`; every non-upload body: 16 KiB. The limit is enforced by a pure ASGI middleware that checks the declared `Content-Length` early but never trusts it: the bytes that actually arrive are counted, so a lying or absent length (chunked) cannot pass. FastAPI's own `max_body_size` was tried and rejected because it answers in plain text.
- Exactly two file parts (`contract`, `invoice`); extra fields, extra files and too many parts are 400 `MALFORMED_REQUEST`.
- The file type is decided **from the bytes** (`%PDF-` means PDF, a NUL byte in a non-PDF is refused, otherwise text). The extension and the declared MIME type must agree with it (`DOCUMENT_TYPE_MISMATCH`).
- Client filenames never become paths. Files are written under application-generated names (`contract.txt`, `invoice.pdf`) in a per-request temporary directory that is removed in a `finally`. A sanitized display name is echoed back only in `submitted_filenames`.
- Document identity remains the content hash (ADR-005); the filename plays no part.
- Layered size protection (see mutation experiment A): the middleware, the per-file check and the ingestion layer's own limit each refuse an oversize file.

### 6. Offline default and live mode

The default mode is `offline`: extraction is the labeled `offline-demo-simulated` provider, a closed catalog keyed by the SHA-256 of the five bundled synthetic documents. A document not in the catalog is refused (`DEMO_DOCUMENT_NOT_SUPPORTED`), never guessed at. Every submission response carries `provider_mode` and `simulated`; `/health` reports `live_provider_called: false`.

Live Gemini is available only through trusted **server** configuration (`AWRE_API_MODE=gemini` plus the existing `AWRE_PROVIDER`, `AWRE_ENABLE_LIVE_LLM`, `GEMINI_API_KEY`, `GEMINI_MODEL`). Missing variables stop the server at start-up with an error that names only the variable names; there is no silent fallback to the simulated provider. Only this mode reads `.env`. The offline API passes its settings to the ingestion layer through a context-local override (`awre.config.use_settings`) so it never reads `.env` at all (API-048). The gemini mode was **not exercised** in this task (no live call was made); its guards are tested only for start-up validation.

### 7. Local-only posture

`python -m awre.api` binds to `127.0.0.1:8000` and refuses a non-loopback host unless `--i-understand-this-api-is-unauthenticated` is passed. There is no authentication, authorization, TLS, rate limiting or CORS configuration. Review decisions are recorded with the fixed actor `UNAUTHENTICATED_LOCAL_REQUEST`; the API does not accept a reviewer identity because it could not verify one.

## Consequences

- A caller must read `data.outcome` or `error.code`; the status alone is not enough. This is deliberate and documented.
- The mapping table is a second place that must be updated when a new outcome is added. The cost is accepted because the failure mode is a loud 500 and a failing test, not a silent 200.
- Persisted `source_filename` is the generated name, not the client's; the original name is returned only in the submission response and is not stored. This is a documented limitation.
- The offline mode demonstrates the contract but proves nothing about extraction accuracy on real documents.

## Not decided here

Authentication and authorization, multi-user review ownership, webhooks, rate limiting, a UI, and deployment. Each needs its own requirement and ADR.
