# AI Workflow Reliability Engine (AWRE)

AWRE is a local Python project for reliable processing of **synthetic** contract and invoice documents. The intended pipeline is:

Document Ingestion → LLM Extraction → Structured Output Validation → Independent Evidence Verification → Business Rules → Workflow Orchestration → Human Review → Audit Trail

The repository currently implements the foundation through independent evidence verification (Day 001) and a demonstration business-validation layer for one contract and one invoice (Day 002 Task 001), plus in-memory duplicate detection and idempotency (Day 002 Task 002) and in-memory workflow orchestration with exception routing (Day 002 Task 003). Persistent storage, an API, n8n, a dashboard, an approval interface and persistent audit storage are **NOT IMPLEMENTED**, and the registry and the workflow ledger do not survive a process restart. Passing business rules, a duplicate-free invoice, or a `READY_FOR_HUMAN_REVIEW` routing result is not financial approval, and no payment capability exists. A single live Gemini smoke test on one synthetic invoice has passed; this is not evidence of general accuracy or production readiness.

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
| Financial approval, payment handling | NOT IMPLEMENTED (reports fix `financial_approval=False`, `payment_action=False`) |
| Approval interface, persistent review queue, notifications | NOT IMPLEMENTED |
| n8n, API, dashboard, persistent storage | NOT IMPLEMENTED (Day 003 and later) |

## Requirements

- Python 3.12 or later (offline suite observed passing on CPython 3.12.10 on Windows)
- Runtime packages pinned in `pyproject.toml`: `pydantic==2.14.4`, `pypdf==7.4.2`, `google-genai==3.12.0`
- Test extra: `pytest==9.2.0` via `.[dev]`

## Setup on Windows (PowerShell)

```powershell
git clone https://github.com/kotb93021/ai-workflow-reliability-engine.git
cd ai-workflow-reliability-engine
git checkout main
git pull origin main

py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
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
python -m pip install -e ".[dev]"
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
- Case studies: `docs/case-studies/valid-evidence-wrong-ai-claim.md`, `docs/case-studies/ai-error-versus-business-discrepancy.md`, `docs/case-studies/beyond-file-hash-duplicate-detection.md`, `docs/case-studies/from-ai-extraction-to-safe-workflow-routing.md`
- Learning notes: `docs/learning/day-001.md`, `docs/learning/day-002.md`
- Live execution policy: `docs/decisions/ADR-011-live-execution-policy.md`
- Business validation policy: `docs/decisions/ADR-012-business-validation-policy.md`
- Business identity and deduplication: `docs/decisions/ADR-013-business-identity-and-deduplication.md`
- Idempotency and replay: `docs/decisions/ADR-014-idempotency-and-replay-policy.md`
- Workflow state and routing policy: `docs/decisions/ADR-015-workflow-state-and-routing-policy.md`
- Workflow idempotency and recovery: `docs/decisions/ADR-016-workflow-idempotency-and-recovery.md`

## Safety

Documents and model outputs are untrusted data. Extraction and verification do not approve payments. Schema validity is not factual accuracy. Evidence existence is not field support. Live calls remain opt-in. This prototype is not a production security boundary.
