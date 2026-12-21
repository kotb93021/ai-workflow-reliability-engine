# Setup, development and historical operating notes

This document preserves the detailed setup, configuration, API, demonstration and live-opt-in material that previously lived in the main README. The landing page is [`README.md`](../../README.md). Product startup is also documented in [`docs/demo/product-demonstration.md`](../demo/product-demonstration.md).

## Requirements

- Python 3.12 or later. Offline suite observed passing on CPython 3.12.10 on Windows.
- Runtime packages pinned in `pyproject.toml`: `pydantic==2.14.4`, `pypdf==7.4.2`, `google-genai==3.12.0`
- API extra (`.[api]`): `fastapi==0.168.3`, `uvicorn==0.58.0`, `python-multipart==0.0.37`. The core engine does not import them.
- Test extra (`.[dev]`): `pytest==9.2.0`, `httpx==0.29.0`. API tests need both extras: `.[api,dev]`
- Quality extra (`.[quality]`): `ruff==0.17.8`, `mypy==2.5.0`, `coverage==7.18.0`, `pytest-cov==7.1.0`, `bandit==1.9.4`, `pip-audit==2.10.1`
- Browser extra (`.[browser]`): `playwright==1.51.0`. Not required by the default suite.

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

The bash flow was verified on earlier Day 001 Linux hosts. It was not re-run for the Day 005 Task 003 release. n8n install and the PowerShell stack launcher are Windows scripts.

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
- The offline test suite ignores the local `.env` and clears configuration variables, so it stays offline even when a real key is present.
- `gemini-3.8-flash` was confirmed available on 2026-12-20 via a model metadata lookup and one live run. Availability can change. This repository makes no pricing claims.

The default API and dashboard path do not require `.env`. Day 005 Task 003 did not read or modify `.env`.

## Default offline execution

Mock is the default. No API key is required.

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe scripts\offline_foundation_demo.py
.\.venv\Scripts\python.exe -m ruff check src tests scripts integrations
.\.venv\Scripts\python.exe -m ruff format --check src tests scripts integrations
.\.venv\Scripts\python.exe -m mypy --config-file pyproject.toml
.\.venv\Scripts\python.exe -m pytest --cov=awre --cov-branch --cov-report=term-missing
.\.venv\Scripts\python.exe -m bandit -c pyproject.toml -r src/awre -ll
.\.venv\Scripts\python.exe -m pip_audit --progress-spinner off
.\.venv\Scripts\python.exe scripts\benchmark_workflows.py
```

The demo uses simulated provider output. A verified outcome is not financial approval.

### Component demonstrations

```powershell
.\.venv\Scripts\python.exe scripts\offline_business_validation_demo.py
.\.venv\Scripts\python.exe scripts\offline_business_validation_demo.py --all
.\.venv\Scripts\python.exe scripts\offline_deduplication_demo.py
.\.venv\Scripts\python.exe scripts\offline_workflow_demo.py
.\.venv\Scripts\python.exe scripts\offline_persistence_demo.py
.\.venv\Scripts\python.exe scripts\offline_api_demo.py
.\.venv\Scripts\python.exe scripts\offline_n8n_demo.py
```

These scripts use simulated extraction. They are not Gemini output.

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

## HTTP API

A small local FastAPI backend over the existing engine. It is a local demo API: no authentication, no TLS, no rate limiting, offline and simulated by default. It binds to `127.0.0.1` and must not be exposed to a network.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev]"
.\.venv\Scripts\python.exe -m awre.api
```

Swagger UI: <http://127.0.0.1:8000/docs>. Health: <http://127.0.0.1:8000/health>. Stop with `Ctrl+C`. Options: `--host`, `--port`. A non-loopback host is refused unless `--i-understand-this-api-is-unauthenticated` is also given. The default API database is `runtime\awre-api.db` when the API is started directly; the owner stack uses `runtime\n8n\stack\awre-stack.db`. Override with `$env:AWRE_API_DATABASE_PATH`.

Submit the bundled synthetic documents from a second PowerShell window (use `curl.exe`, not the `curl` alias):

```powershell
curl.exe -X POST http://127.0.0.1:8000/api/v1/workflows -H "Idempotency-Key: demo-001" `
  -F "contract=@samples\contracts\valid-contract-001.txt;type=text/plain" `
  -F "invoice=@samples\invoices\matching-invoice-001.txt;type=text/plain"
```

### Modes

| Mode | How | Behavior |
| --- | --- | --- |
| `offline` (default) | nothing to set | The labeled `offline-demo-simulated` provider replays a closed catalog of bundled synthetic documents. It is not an AI model and refuses any other document (`DEMO_DOCUMENT_NOT_SUPPORTED`). The launcher and product demo do not read `.env`. No key is needed. |
| `gemini` | server environment only: `AWRE_API_MODE=gemini`, `AWRE_PROVIDER=gemini`, `AWRE_ENABLE_LIVE_LLM=true`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Calls the live provider. Missing variables stop the server at start-up. Day 004 Task 003 used an isolated live API process. |

### Endpoints

| Method and path | Purpose |
| --- | --- |
| `GET /health` | Service health, schema version, mode, `simulated`, `live_provider_called` |
| `POST /api/v1/workflows` | Multipart `contract` + `invoice` files, required `Idempotency-Key` header |
| `GET /api/v1/workflows` | Stored executions, oldest first; filter `outcome`; `limit`, `offset` |
| `GET /api/v1/workflows/{execution_id}` | One stored execution with stage results, ordered events, business and duplicate reports, and original provenance |
| `GET /api/v1/invoices` | Registered invoice records |
| `GET /api/v1/reviews` | Review queue |
| `GET /api/v1/reviews/{review_item_id}` | One review item, its state and its decision history |
| `POST /api/v1/reviews/{review_item_id}/decision` | JSON `{"disposition", "expected_version", "note"?}` |
| `GET /api/v1/metrics` | Counts of persisted rows |

Dashboard routes: `GET /dashboard` and `GET /dashboard/` (redirect). Swagger UI is `/docs`.

Responses use `{"api_version": "v1", "data": ...}`; errors use `{"api_version": "v1", "error": {"code", "message", "retryable", "details"}}`. HTTP 200 does not mean an invoice is correct: read `data.outcome`. Retryable failures are 503; for `COMMIT_OUTCOME_UNCERTAIN` repeat the same request with the same key. See [`docs/decisions/ADR-019-api-contract-and-error-semantics.md`](../decisions/ADR-019-api-contract-and-error-semantics.md).

## Operations dashboard

Start the local API or the local stack, then open `http://127.0.0.1:8000/dashboard`. Dashboard submissions call FastAPI directly. They do not pass through n8n.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1 -AwreOnly
```

The dashboard cannot show a stored source-document preview, live stage progress, or n8n health. See [`docs/decisions/ADR-028-dashboard-architecture.md`](../decisions/ADR-028-dashboard-architecture.md).

Browser tests need the pinned Playwright extra and Chromium:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[api,dev,browser]"
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m pytest tests\browser\test_dashboard_browser.py -m dashboard_browser
```

## n8n integration

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_local_n8n.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_local_stack.ps1
curl.exe -s -X POST "http://127.0.0.1:5678/webhook/awre-submit" -H "Idempotency-Key: demo-001" -F "contract=@samples/contracts/valid-contract-001.txt" -F "invoice=@samples/invoices/matching-invoice-001.txt"
.\.venv\Scripts\python.exe -m pytest -m n8n_runtime
```

The default `pytest` run does not need n8n. The committed workflow export has `active: false`; activation is the explicit publish step performed by the stack launcher. Stop the stack with `scripts\start_local_stack.ps1 -Action stop`. Details: [`integrations/n8n/README.md`](../../integrations/n8n/README.md).

## Live Gemini smoke test

Status: executed once on 2026-12-20 and passed for one synthetic invoice. See [`docs/verification/day-001-windows-setup.md`](../verification/day-001-windows-setup.md).

Live execution is explicit opt-in and requires `--live`, `AWRE_ENABLE_LIVE_LLM=true`, a `GEMINI_API_KEY`, and a `GEMINI_MODEL`. Put the key into the ignored `.env` file yourself. Do not paste it into chat, Git, or command lines. Without the opt-in the script refuses and exits with code 2 without any network request.

Day 005 Task 003 did not run this script.

## Bounded live n8n validation

Status: executed once on 2026-12-21. See [`docs/verification/day-004-task-003.md`](../verification/day-004-task-003.md).

```powershell
.\.venv\Scripts\python.exe scripts\live_end_to_end_demo.py --live --evidence docs\verification\evidence\day-004-live-e2e.json
```

Running this command may consume paid Gemini API usage. Without `--live` the script exits with code 2 and makes no generation request. Pytest and GitHub Actions do not run this harness. Day 005 Task 003 did not rerun it.

## Troubleshooting

Use [`docs/demo/product-demonstration.md`](../demo/product-demonstration.md) for startup symptoms. Historical ingestion line-ending failures are covered above. Occupied ports are explicit errors; the launcher does not stop a process it did not start.

## Safety

Documents and model outputs are untrusted data. Extraction and verification do not approve payments. Live calls remain opt-in. This prototype is not a production security boundary.
