# AI Workflow Reliability Engine (AWRE)

[![CI](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/kotb93021/ai-workflow-reliability-engine/actions/workflows/ci.yml)

AWRE is a local Python project for reliable processing of **synthetic** contract and invoice documents. The intended pipeline is:

Document Ingestion → LLM Extraction → Structured Output Validation → Independent Evidence Verification → Business Rules → Workflow Orchestration → Human Review → Audit Trail

The repository currently implements the foundation through independent evidence verification (Day 001) and a demonstration business-validation layer for one contract and one invoice (Day 002 Task 001), plus in-memory duplicate detection and idempotency (Day 002 Task 002) and in-memory workflow orchestration with exception routing (Day 002 Task 003). Day 003 Task 001 adds an optional durable SQLite mode for the registry, the workflow ledger and the review items, with an atomic finalization transaction (single file, single machine, synthetic data; not production-ready). The in-memory mode remains the default and is unchanged. Day 003 Task 002 adds a small local FastAPI backend (offline and simulated by default, no authentication, bound to 127.0.0.1) with persistent execution history, invoice records, a human review queue with decision history and operational counts. Day 003 Task 003 adds a local n8n workflow that forwards documents to that API and routes the reply. Day 004 Task 001 hardens that local stack: workflow updates keep the n8n data directory, oversized uploads are rejected without a retry, and each stored execution keeps the extraction provenance that produced it. The workflow is unauthenticated, bound to loopback, and not production-ready. Day 005 Task 001 adds a local operations dashboard at `/dashboard`. Day 005 Task 002 adds reproducible local startup and an isolated product demonstration. Production authentication, an approval interface, extraction caching, automatic key expiry and a privacy-safe production store are **NOT IMPLEMENTED**. Passing business rules, a duplicate-free invoice, or a `READY_FOR_HUMAN_REVIEW` routing result is not financial approval, and no payment capability exists. A single live Gemini smoke test on one synthetic invoice has passed, and Day 004 Task 003 ran two live synthetic n8n workflows. Neither result is evidence of general accuracy or production readiness.

Repository: <https://github.com/kotb93021/ai-workflow-reliability-engine> (public). Development happens on the `main` branch.

## Status summary

| Capability | Status |
| --- | --- |
| Local TXT/PDF ingestion | IMPLEMENTED, OFFLINE VERIFIED |
| Offline mock extraction | IMPLEMENTED, OFFLINE VERIFIED |
| Schema validation | IMPLEMENTED, OFFLINE VERIFIED |
| Independent evidence and semantic verification | IMPLEMENTED, OFFLINE VERIFIED |
| Foundation pipeline and e2e tests | IMPLEMENTED, OFFLINE VERIFIED |
| Offline demo | IMPLEMENTED, OFFLINE VERIFIED |
| Gemini adapter and smoke-test guards | IMPLEMENTED, OFFLINE VERIFIED |
| Local `.env` configuration loading | IMPLEMENTED, OFFLINE VERIFIED |
| Offline test suite on Windows / PowerShell | VERIFIED (CPython 3.12.10, Windows 10.0.26300) |
| Live Gemini smoke test | EXECUTED ONCE, PASSED (`gemini-3.8-flash`, one synthetic invoice; see `docs/verification/day-001-windows-setup.md`) |
| Business validation (`business-policy-v1`, RULE-001 to RULE-005, verified input gate) | IMPLEMENTED AS A DEMONSTRATION POLICY, OFFLINE VERIFIED (in memory; no duplicates, taxes, installments, partial payments, or amendments) |
| Duplicate detection and idempotency (`dedup-policy-v1`: exact file hash, verified vendor + invoice ID identity, conflicts, idempotency keys, replay) | IMPLEMENTED AS A DEMONSTRATION POLICY, OFFLINE VERIFIED (in-memory registry only; not persistent, not distributed, no fuzzy vendor matching) |
| Workflow orchestration and exception routing (`workflow-policy-v1`: state machine, 14-row routing precedence, 15 exception categories with retry disposition, workflow-level idempotency ledger, in-memory review items, execution evidence) | IMPLEMENTED AS A DEMONSTRATION POLICY, OFFLINE VERIFIED (in memory only; no automatic retry; not distributed; not exactly-once; provider calls may recur on retry) |
| Durable SQLite persistence (`awre.persistence`: schema v3 with checksummed migrations, persistent registry and ledger, persisted review items and ordered events, extraction provenance, exact `Decimal` text, validated on load) | IMPLEMENTED, OFFLINE VERIFIED (standard-library `sqlite3`, one file on one machine, synthetic data; optional, in-memory remains the default) |
| Atomic workflow finalization (registration, dedup result, workflow result, events and review item in one transaction; in-transaction idempotency recheck; fault points A to G; rolled-back and uncertain outcome classes) | IMPLEMENTED, OFFLINE VERIFIED (threads with separate connections and sequential separate processes; not distributed, not exactly-once, concurrent provider calls are not prevented) |
| Financial approval, payment handling | NOT IMPLEMENTED (reports fix `financial_approval=False`, `payment_action=False`; the database enforces both as 0) |
| Local FastAPI backend (`awre.api`: submission with required `Idempotency-Key`, bounded uploads, durable history, invoice records, review queue, metrics, Swagger UI) | IMPLEMENTED (default mode remains the labeled offline simulation of 5 bundled synthetic documents; local and unauthenticated; Day 004 Task 003 used an isolated live API process) |
| Human review state management (OPEN, ACKNOWLEDGED, CORRECTION_REQUESTED, CLOSED; optimistic version check; append-only decision history; schema v2 migration) | IMPLEMENTED, OFFLINE VERIFIED (a decision is a case event, not a financial approval; no reviewer identity) |
| Local n8n workflow (`integrations/n8n`: webhook, binary forwarding, outcome routing, same-key retry guidance) | IMPLEMENTED WITH REAL n8n 2.50.16 (loopback only, unauthenticated; default extraction remains simulated; Day 004 Task 003 used an isolated live n8n instance; not production-ready) |
| Non-destructive n8n updates, process-identity checks, oversized-upload rejection, persistent execution provenance (schema v3) | IMPLEMENTED (Day 004 Task 001 offline hardening; Day 004 Task 003 observed live provenance on the isolated experiment) |
| Local operations dashboard (`/dashboard`: overview, submission, workflow inspector, review center, invoice registry, system) | IMPLEMENTED, LOCAL ONLY (same-origin client of the existing API; unauthenticated; not an approval interface) |
| Isolated product demonstration and dashboard-only startup | IMPLEMENTED, LOCAL ONLY (simulated extraction; separate demo database; not a live Gemini run) |
| Approval interface, notifications, production authentication | NOT IMPLEMENTED |
| Extraction caching, automatic idempotency-key expiry, privacy-safe production storage | NOT IMPLEMENTED (keys are kept indefinitely; evidence quotes are stored in plain text) |
| Engineering quality gates (Ruff, Mypy, coverage, Bandit, pip-audit), offline benchmark, GitHub Actions CI | IMPLEMENTED (Day 004 Task 002; see `docs/reliability/quality-gates.md`. CI status is the published Actions run, not the YAML file) |
| Bounded live Gemini validation through n8n, FastAPI, verification, business rules, SQLite and review | EXECUTED ONCE (Day 004 Task 003; two synthetic workflows, four generation attempts; not general accuracy; default execution remains offline) |

## Requirements

- Python 3.12 or later (offline suite observed passing on CPython 3.12.10 on Windows)
- Runtime packages pinned in `pyproject.toml`: `pydantic==2.14.4`, `pypdf==7.4.2`, `google-genai==3.12.0`
- API extra (`.[api]`): `fastapi==0.168.3`, `uvicorn==0.58.0`, `python-multipart==0.0.37`. The core engine does not import them.
- Test extra (`.[dev]`): `pytest==9.2.0`, `httpx==0.29.0` (the API tests need both extras: `.[api,dev]`)
- Quality extra (`.[quality]`): `ruff==0.17.8`, `mypy==2.5.0`, `coverage==7.18.0`, `pytest-cov==7.1.0`, `bandit==1.9.4`, `pip-audit==2.10.1`
- Observed in this environment: CPython 3.12.10, starlette 1.11.2 (installed by FastAPI), anyio 4.16.0, h11 0.16.0

## Setup on Windows (PowerShell)

```powershell
git clone https://github.com/kotb93021/ai-workflow-reliability-engine.git
cd ai-workflow-reliability-engine
git checkout main
git pull origin main

py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev,quality]"
```

If the repository already exists locally, skip the clone and run `git checkout main` and `git pull origin main` inside it.

### Line endings on Windows

Fixtures under `samples/` and `tests/fixtures/` are hashed and parsed byte-for-byte. The repository's `.gitattributes` pins LF (`* text=auto eol=lf`, `*.pdf binary`) so that `core.autocrlf=true` cannot rewrite them. If a clone predates `.gitattributes` and ingestion tests fail with CRLF-related hash or "Broken xref table" errors, re-create the working tree files after pulling the latest `main`.

## Setup on Linux / macOS (bash)

```bash
git clone https://github.com/kotb93021/ai-workflow-reliability-engine.git
cd ai-workflow-reliability-engine
git checkout main && git pull origin main
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[api,dev,quality]"
```

The bash flow was verified on earlier Day 001 Linux hosts. It was not re-run in the most recent session.

## Configuration (`.env`)

Configuration is read from the process environment and from an optional local `.env` file in the project root. The `.env` file is ignored by Git (`.gitignore`), must never be committed, and must contain no real secrets in any tracked file.

Create it from the template (`.env.example` holds placeholders only):

```powershell
Copy-Item .env.example .env
```

Offline defaults:

```dotenv
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.8-flash
GEMINI_TIMEOUT_SECONDS=30
AWRE_PROVIDER=mock
AWRE_ENABLE_LIVE_LLM=false
```

Rules (requirement REQ-015):

- The application (`awre.config.load_settings`) and `scripts/gemini_smoke_test.py` share one loader.
- A non-blank process environment variable overrides the `.env` value. A blank or unset one falls back to `.env`.
- Supported syntax: `KEY=VALUE`, `export KEY=VALUE`, `#` comments, quoted values, LF or CRLF, UTF-8 with or without BOM.
- Malformed lines and duplicate keys raise an error naming only the line number or key. Error messages and `repr(Settings)` never include values.
- `AWRE_ENV_FILE` selects a different file. A missing `.env` yields offline defaults.
- The offline test suite ignores your local `.env` and clears configuration variables, so it stays offline even when a real key is present.
- `gemini-3.8-flash` was confirmed available on 2026-12-20 via a model metadata lookup and one live run. Availability can change. This repository makes no pricing claims.

## Default offline execution

Mock is the default. No API key is required.

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe scripts\offline_foundation_demo.py
.\.venv\Scripts\python.exe -m ruff check src tests scripts integrations
.\.venv\Scripts\python.exe -m ruff format --check src tests scripts integrations
.\.venv\Scripts\python.exe -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -m pytest --cov=awre --cov-branch --cov-report=term-missing
.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r src/awre
.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off
.\.venv\Scripts\python.exe scripts\benchmark_workflows.py
```

The demo uses simulated provider output. A verified outcome is not financial approval.

### Business validation demo

```powershell
.\.venv\Scripts\python.exe scripts\offline_business_validation_demo.py
.\.venv\Scripts\python.exe scripts\offline_business_validation_demo.py --all
```

The first command contrasts an AI extraction error (`SOURCE_VERIFICATION_REQUIRED`) with a genuine invoice-versus-contract discrepancy (`BUSINESS_EXCEPTION`). The second prints the outcome of every synthetic scenario. Extraction results are simulated by an offline scripted provider and are not Gemini output. No network request is made.

### Duplicate detection and idempotency demo

```powershell
.\.venv\Scripts\python.exe scripts\offline_deduplication_demo.py
```

Runs eight steps (new invoice, identical file, renamed file, PDF re-export, conflicting amount, safe replay, key conflict, different invoice) and prints the in-memory registry size after each step. Extraction is simulated and registration means "seen", not approved. The registry is discarded when the process exits.

### Workflow orchestration and exception routing demo

```powershell
.\.venv\Scripts\python.exe scripts\offline_workflow_demo.py
```

Runs ten requests end to end (valid new invoice, incorrect AI extraction, genuine business discrepancy, exact duplicate, business duplicate, conflicting duplicate, provider timeout, idempotent replay, idempotency conflict, changed contract under an existing key). For each step it prints the stage results, routing outcome, reason codes, retry eligibility, provider calls, registry size, review item count and replay references. Extraction is simulated and is not Gemini output; no API key is used. The registry and the ledger are discarded when the process exits.

### Durable persistence demo

```powershell
.\.venv\Scripts\python.exe scripts\offline_persistence_demo.py
```

Runs ten steps against a real SQLite database in a temporary directory: a valid invoice, a simulated restart, an exact duplicate, a replay, an idempotency conflict, an injected failure before commit (rolled back, row counts unchanged), its retry, an injected failure after commit (uncertain, rows committed), its retry (replay), and four concurrent submissions of one invoice. Row counts are read by a separate read-only SQL connection, SQLite's `integrity_check` is run at the end, and the temporary database is deleted before the script exits. Extraction is simulated and is not Gemini output; no API key is used and no network request is made.

### Using the durable mode

```python
from awre.persistence import open_stores

stores = open_stores("path/to/awre.db")          # creates and migrates the file on first use
service = WorkflowService(
    pipeline, business, DeduplicationService(stores.registry), stores.ledger,
    finalization=stores.boundary,                 # omit this argument for non-atomic stores
)
...
stores.close()
```

Build one `stores` per thread (one connection per thread). The registry, the ledger and the boundary from one `open_stores()` call share a connection, which is what makes the finalization transaction atomic. Database files (`*.db`, `*.db-wal`, `*.db-shm`, `*.db-journal`) are ignored by Git and must never be committed.

## HTTP API (Day 003 Task 002)

A small local FastAPI backend over the existing engine. **It is a local demo API: no authentication, no TLS, no rate limiting, offline and simulated by default.** It binds to `127.0.0.1` and must not be exposed to a network.

### Start it (Windows PowerShell)

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
.\.venv\Scripts\python.exe -m awre.api
```

Then open Swagger UI at <http://127.0.0.1:8000/docs> (OpenAPI JSON: <http://127.0.0.1:8000/openapi.json>, health: <http://127.0.0.1:8000/health>). Stop the server with `Ctrl+C`. Options: `--host`, `--port`. A non-loopback host is refused unless `--i-understand-this-api-is-unauthenticated` is also given. The database is `runtime\awre-api.db` (ignored by Git); override it with `$env:AWRE_API_DATABASE_PATH`.

Submit the bundled synthetic documents from a second PowerShell window (use `curl.exe`, not the `curl` alias):

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/workflows -H "Idempotency-Key: demo-001" `
  -F "contract=@samples\contracts\valid-contract-001.txt;type=text/plain" `
  -F "invoice=@samples\invoices\matching-invoice-001.txt;type=text/plain"
```

### Modes

| Mode | How | Behavior |
| --- | --- | --- |
| `offline` (default) | nothing to set | The labeled `offline-demo-simulated` provider replays the five bundled synthetic documents (closed catalog keyed by content hash). It is **not an AI model** and refuses any other document (`DEMO_DOCUMENT_NOT_SUPPORTED`). `.env` is never read; no key is needed. |
| `gemini` | server environment only: `AWRE_API_MODE=gemini`, `AWRE_PROVIDER=gemini`, `AWRE_ENABLE_LIVE_LLM=true`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Calls the live provider. Missing variables stop the server at start-up (naming only the variables); there is no silent fallback. **Not exercised in Day 003 Task 002 or Day 004 Task 001.** |

### Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Service health, schema version, mode, `simulated`, `live_provider_called` |
| `POST /api/v1/workflows` | Multipart `contract` + `invoice` files, required `Idempotency-Key` header; runs the workflow and stores the result |
| `GET /api/v1/workflows` | Stored executions, oldest first; filter `outcome`; `limit` (1 to 200, default 50), `offset` |
| `GET /api/v1/workflows/{execution_id}` | One stored execution with stage results, ordered events, business and duplicate reports, and the original execution provenance |
| `GET /api/v1/invoices` | Registered invoice records (exact decimal text); filters `invoice_id`, `currency` |
| `GET /api/v1/reviews` | Review queue; filters `state`, `routing_outcome` |
| `GET /api/v1/reviews/{review_item_id}` | One review item, its state and its decision history |
| `POST /api/v1/reviews/{review_item_id}/decision` | JSON `{"disposition", "expected_version", "note"?}`; records a case decision |
| `GET /api/v1/metrics` | Counts of persisted rows (executions by outcome, invoices, reviews by state, decisions, open cases) |

Responses use `{"api_version": "v1", "data": ...}`; errors use `{"api_version": "v1", "error": {"code", "message", "retryable", "details"}}`. **HTTP 200 does not mean an invoice is correct:** read `data.outcome`. Retryable failures are 503; for `COMMIT_OUTCOME_UNCERTAIN` repeat the same request with the same key. The full status-code table is in `docs/requirements/requirements.md` and `docs/decisions/ADR-019-api-contract-and-error-semantics.md`.

A submission, a historical detail and an idempotent replay report the current server mode separately from `execution_provenance`. New executions store the provider evidence that actually ran, separately for the contract and the invoice. A record written before provenance support returns `NOT_RECORDED`. The current server mode is not copied into that historical field. A replay returns the stored provenance and does not re-extract because the provider configuration changed. `financial_approval` and `payment_action` stay false. See ADR-024.

### Architecture

```mermaid
flowchart LR
    C[Client] --> U[Uvicorn 127.0.0.1]
    U --> M[Body limit middleware]
    M --> R[FastAPI routers]
    R -->|worker thread| S[PersistentStores]
    S --> W[WorkflowService: ingestion, extraction, verification,<br/>business rules, deduplication, routing]
    W --> P[Provider: offline-demo-simulated<br/>or Gemini by server config]
    S --> DB[(SQLite schema v3)]
```

### Human review states

```mermaid
stateDiagram-v2
    [*] --> OPEN
    OPEN --> ACKNOWLEDGED: ACKNOWLEDGE
    OPEN --> CORRECTION_REQUESTED: REQUEST_CORRECTION
    OPEN --> CLOSED: CLOSE_CASE
    ACKNOWLEDGED --> CORRECTION_REQUESTED: REQUEST_CORRECTION
    ACKNOWLEDGED --> CLOSED: CLOSE_CASE
    CORRECTION_REQUESTED --> ACKNOWLEDGED: ACKNOWLEDGE
    CORRECTION_REQUESTED --> CLOSED: CLOSE_CASE
```

A decision must send the `expected_version` it last read; a stale version is a 409 and nothing is recorded. A decision is **not** a financial approval and triggers nothing: no payment, no notification, no webhook. The recorded actor is always `UNAUTHENTICATED_LOCAL_REQUEST`.

### Database migration

Schema version 2 adds `review_states` and the append-only `review_decisions` (ADR-020). Schema version 3 adds `extraction_provenance` (ADR-024). The published version 1 and version 2 migrations are unchanged. An existing database upgrades in place on first start. Historical rows without provenance stay valid and are returned as `NOT_RECORDED`. A database from a newer version is refused.

### Offline API demo

```powershell
.\.venv\Scripts\python.exe scripts\offline_api_demo.py
```

Runs nine scenarios (valid new invoice, genuine overbilling, wrong simulated AI extraction, exact duplicate, idempotent replay, idempotency conflict, review acknowledgement, stale review version, persistent history after restart) on a temporary database, then starts a real server on a free `127.0.0.1` port for a loopback smoke test (health, Swagger UI, submission, replay, oversize upload, review decision, restart), and stops every server it started. The exit code is 0 only if all checks pass. Everything is simulated; no `.env` is read and no network request leaves the machine.

### API security and deployment limits

- No authentication or authorization, no TLS, no rate limiting, no CORS configuration: local use only.
- Uploads: two files, per-file limit (`AWRE_MAX_FILE_BYTES`) and a total body limit of twice that plus 16 KiB, PDF page limit, content-based type detection, generated on-disk names, temporary directories removed after every request.
- The persisted `source_filename` is the generated name; the client's filename is returned only in the submission response.
- Not implemented: notifications, payment or approval endpoints, extraction caching, key expiry, multi-user review ownership.

## Operations dashboard (Day 005 Task 001)

Start the local API or the local stack, then open `http://127.0.0.1:8000/dashboard`. Dashboard submissions call FastAPI directly. They do not pass through n8n.

Already installed startup:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -AwreOnly
```

Isolated product demonstration, which does not use the owner database:

```powershell
.\.venv\Scripts\python.exe scripts\product_demo.py
```

See `docs/demo/product-demonstration.md` and `docs/demo/two-minute-demo.md`.

The dashboard is served by the same FastAPI process. It uses the existing endpoints and does not add a second decision engine. HTTP 200 is not business success. Human review is not financial approval, and no payment action exists.

Pages: Overview, Submit documents, Workflow history, Workflow inspector, Review center, Invoice registry, System.

Default tests remain offline:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Browser tests need the pinned Playwright extra and Chromium:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev,browser]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest tests\browser\test_dashboard_browser.py -m dashboard_browser
```

The dashboard cannot show a stored source-document preview, live stage progress, or n8n health. See `docs/decisions/ADR-028-dashboard-architecture.md` and `docs/verification/day-005-task-001.md`.

## n8n integration (Day 003 Task 003)

A pinned, isolated n8n runs beside the offline API. It receives `contract` and `invoice` plus an `Idempotency-Key`, forwards both files and the same key to `POST http://127.0.0.1:8000/api/v1/workflows`, and returns a routed automation response. AWRE remains the decision engine. The workflow does not approve, pay, close a review, or send a notification.

One-time install, then start:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_local_n8n.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
```

| Service | URL |
| --- | --- |
| AWRE dashboard | `http://127.0.0.1:8000/dashboard` |
| AWRE Swagger UI | `http://127.0.0.1:8000/docs` |
| n8n editor | `http://127.0.0.1:5678` |
| Webhook | `POST http://127.0.0.1:5678/webhook/awre-submit` |

```powershell
curl.exe -s -X POST "http://127.0.0.1:5678/webhook/awre-submit" -H "Idempotency-Key: demo-001" -F "contract=@samples/contracts/valid-contract-001.txt" -F "invoice=@samples/invoices/matching-invoice-001.txt"
.\.venv\Scripts\python.exe scripts\offline_n8n_demo.py
.\.venv\Scripts\python.exe -m pytest -m n8n_runtime
```

The default `pytest` run does not need n8n. Details, limits and the retry rule are in `integrations/n8n/README.md`. Stop the stack with `scripts\start_local_stack.ps1 -Action stop`.

## Live Gemini smoke test

Status: **EXECUTED ONCE ON 2026-12-20 AND PASSED** (one synthetic invoice; details in `docs/verification/day-001-windows-setup.md`).

Live execution is explicit opt-in and requires all of the following: the `--live` flag, `AWRE_ENABLE_LIVE_LLM=true`, a `GEMINI_API_KEY`, and a `GEMINI_MODEL`. It makes at most one generation request, never falls back to mock, and a successful API response does not pass if semantic verification fails.

1. Put the key into the ignored `.env` file yourself, by editing the file. Do not paste it into chat, Git, or command lines.
2. Temporarily set `AWRE_ENABLE_LIVE_LLM=true` in `.env`, or set it for one PowerShell session only:

```powershell
$env:AWRE_ENABLE_LIVE_LLM = "true"
.\.venv\Scripts\python.exe scripts\gemini_smoke_test.py --live
Remove-Item Env:AWRE_ENABLE_LIVE_LLM -ErrorAction SilentlyContinue
```

3. Restore `AWRE_ENABLE_LIVE_LLM=false` afterwards. Keep the key in `.env`.

Without the opt-in the script refuses and exits with code 2 without any network request.

## Bounded live n8n validation

Status: **EXECUTED ONCE ON 2026-12-21** (two synthetic workflows; see `docs/verification/day-004-task-003.md`).

This harness is separate from the normal offline stack. Running it may consume paid Gemini API usage. It requires `--live`, uses an isolated loopback API, database and n8n instance, and stops after four generation attempts. It does not fall back to mock extraction. Do not put the key on the command line.

```powershell
.\.venv\Scripts\python.exe scripts\live_end_to_end_demo.py --live --evidence docs\verification\evidence\day-004-live-e2e.json
```

Without `--live` the script exits with code 2 and makes no generation request. Pytest and GitHub Actions do not run this harness. Keep `AWRE_ENABLE_LIVE_LLM=false` for normal execution.

## Documentation

- Requirements: `docs/requirements/requirements.md`
- Architecture: `docs/architecture/overview.md`
- Quality gate: `docs/verification/day-001-quality-gate.md`
- Verification: `docs/verification/day-001-task-005.md`
- Windows setup verification: `docs/verification/day-001-windows-setup.md`
- Business validation verification: `docs/verification/day-002-task-001.md`
- Duplicate detection verification: `docs/verification/day-002-task-002.md`
- Workflow orchestration verification: `docs/verification/day-002-task-003.md`
- Day 002 quality gate: `docs/verification/day-002-quality-gate.md`
- Persistence and atomic finalization verification: `docs/verification/day-003-task-001.md`
- API and human review verification: `docs/verification/day-003-task-002.md`
- n8n integration verification: `docs/verification/day-003-task-003.md`
- Day 003 quality gate: `docs/verification/day-003-quality-gate.md`
- Day 004 hardening verification: `docs/verification/day-004-task-001.md`
- Day 004 quality verification: `docs/verification/day-004-task-002.md`
- Day 004 live validation: `docs/verification/day-004-task-003.md`
- Day 004 quality gate: `docs/verification/day-004-quality-gate.md`
- Day 005 dashboard verification: `docs/verification/day-005-task-001.md`
- Quality gates: `docs/reliability/quality-gates.md`
- Security assessment: `docs/reliability/security-assessment.md`
- Performance baseline: `docs/reliability/performance-baseline.md`
- Reliability risk register: `docs/reliability/risk-register.md`
- n8n integration guide: `integrations/n8n/README.md`
- Case studies: `docs/case-studies/valid-evidence-wrong-ai-claim.md`, `docs/case-studies/ai-error-versus-business-discrepancy.md`, `docs/case-studies/beyond-file-hash-duplicate-detection.md`, `docs/case-studies/from-ai-extraction-to-safe-workflow-routing.md`, `docs/case-studies/atomic-workflow-finalization.md`, `docs/case-studies/reliable-ai-workflow-api-contracts.md`, `docs/case-studies/reliable-external-automation-with-n8n.md`, `docs/case-studies/trustworthy-ai-execution-provenance.md`, `docs/case-studies/measuring-ai-workflow-reliability.md`, `docs/case-studies/live-ai-end-to-end-workflow-validation.md`
- Learning notes: `docs/learning/day-001.md`, `docs/learning/day-002.md`, `docs/learning/day-003.md`, `docs/learning/day-004.md`, `docs/learning/day-005.md`
- Live execution policy: `docs/decisions/ADR-011-live-execution-policy.md`
- Business validation policy: `docs/decisions/ADR-012-business-validation-policy.md`
- Business identity and deduplication: `docs/decisions/ADR-013-business-identity-and-deduplication.md`
- Idempotency and replay: `docs/decisions/ADR-014-idempotency-and-replay-policy.md`
- Workflow state and routing policy: `docs/decisions/ADR-015-workflow-state-and-routing-policy.md`
- Workflow idempotency and recovery: `docs/decisions/ADR-016-workflow-idempotency-and-recovery.md`
- SQLite persistence: `docs/decisions/ADR-017-sqlite-persistence.md`
- Atomic workflow finalization: `docs/decisions/ADR-018-atomic-workflow-finalization.md`
- API contract and error semantics: `docs/decisions/ADR-019-api-contract-and-error-semantics.md`
- Human review state management: `docs/decisions/ADR-020-human-review-state-management.md`
- External automation boundaries: `docs/decisions/ADR-021-external-automation-boundaries.md`
- Webhook and retry semantics: `docs/decisions/ADR-022-webhook-and-retry-semantics.md`
- Non-destructive runtime updates: `docs/decisions/ADR-023-non-destructive-runtime-updates.md`
- Persistent execution provenance: `docs/decisions/ADR-024-persistent-execution-provenance.md`
- Engineering quality gates: `docs/decisions/ADR-025-engineering-quality-gates.md`
- Performance measurement policy: `docs/decisions/ADR-026-performance-measurement-policy.md`
- Bounded live validation: `docs/decisions/ADR-027-bounded-live-validation.md`
- Dashboard architecture: `docs/decisions/ADR-028-dashboard-architecture.md`
- Product demonstration: `docs/demo/product-demonstration.md`
- Two-minute walkthrough: `docs/demo/two-minute-demo.md`
- Day 005 Task 002 verification: `docs/verification/day-005-task-002.md`

## Safety

Documents and model outputs are untrusted data. Extraction and verification do not approve payments. Schema validity is not factual accuracy. Evidence existence is not field support. Live calls remain opt-in. This prototype is not a production security boundary.
