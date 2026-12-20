# AI Workflow Reliability Engine (AWRE)

AWRE is a local Python project for reliable processing of **synthetic** contract and invoice documents. The intended pipeline is:

Document Ingestion → LLM Extraction → Structured Output Validation → Independent Evidence Verification → Business Rules → Workflow Orchestration → Human Review → Audit Trail

Day 001 currently implements the foundation through independent evidence verification. Business validation, workflow orchestration, and persistent audit storage are **NOT IMPLEMENTED**. Live Gemini verification is **PENDING**.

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
| Live Gemini smoke test | PENDING |
| Windows verification | PENDING |
| Business validation, n8n, dashboard, persistence | NOT IMPLEMENTED |

## Requirements

- Python 3.12 or later (verified on this implementation host with CPython 3.12.3)
- Runtime packages pinned in `pyproject.toml`: `pydantic==2.14.4`, `pypdf==7.4.2`, `google-genai==3.12.0`
- Test extra: `pytest==9.2.0` via `.[dev]`

The original task requested a local Windows/PowerShell environment. Day 001 implementation hosts were Linux with bash. Windows and PowerShell were not verified.

## Setup (Linux / bash, verified)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

If `python3 -m venv .venv` fails because `ensurepip` is missing:

```bash
python3 -m venv --without-pip .venv
python3 -m pip install --target .venv/lib/python3.12/site-packages pip setuptools wheel
.venv/bin/python3 -m pip install -e ".[dev]"
```

## Default offline execution

Mock is the default. No API key is required.

```bash
.venv/bin/python3 -m pytest
.venv/bin/python3 scripts/offline_foundation_demo.py
```

The demo uses simulated provider output. A verified outcome is not financial approval.

## Live Gemini smoke test

Status: **LIVE SMOKE TEST PREPARED / LIVE EXECUTION PENDING.**

```bash
export AWRE_ENABLE_LIVE_LLM=true
export GEMINI_MODEL=gemini-3.8-flash
# GEMINI_API_KEY must already be present in the environment or in an ignored .env file.
.venv/bin/python3 scripts/gemini_smoke_test.py --live
```

A successful API response does not pass if semantic verification fails. Do not put a real key in Git, chat, or command output. This repository does not claim current model availability or pricing.

## Windows PowerShell instructions

Documented, not verified. These commands assume the repository has already been transferred to the owner computer.

Obtain the repository after an authorized transfer:

```powershell
git clone https://github.com/kotb93021/ai-workflow-reliability-engine.git
cd ai-workflow-reliability-engine
git checkout cursor/day-001-task-001-setup-3a9d
git rev-parse HEAD
git branch --show-current
```

If using a Git bundle instead of GitHub, after the bundle file is actually available locally:

```powershell
git clone awre-day-001.bundle ai-workflow-reliability-engine
cd ai-workflow-reliability-engine
git checkout cursor/day-001-task-001-setup-3a9d
git rev-parse HEAD
```

Create the environment and install the actual `pyproject.toml` dependencies:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe scripts\offline_foundation_demo.py
```

Live smoke test, with the key supplied locally and not written into the command:

```powershell
$env:GEMINI_MODEL = "gemini-3.8-flash"
$env:AWRE_ENABLE_LIVE_LLM = "true"
# Set GEMINI_API_KEY in this session from a local secret store or ignored .env file.
# Do not paste the key into chat, Git, or a recorded command history if that history is shared.
.\.venv\Scripts\python.exe scripts\gemini_smoke_test.py --live
Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:AWRE_ENABLE_LIVE_LLM -ErrorAction SilentlyContinue
Remove-Item Env:GEMINI_MODEL -ErrorAction SilentlyContinue
```

## Owner transfer commands

This agent did not push. After separate owner authorization, a transfer to the confirmed destination can use:

```bash
git remote -v
git push -u origin cursor/day-001-task-001-setup-3a9d
```

Do not push to an unrelated repository. Do not force-push. Do not change repository visibility.

## Documentation

- Requirements: `docs/requirements/requirements.md`
- Architecture: `docs/architecture/overview.md`
- Quality gate: `docs/verification/day-001-quality-gate.md`
- Verification: `docs/verification/day-001-task-005.md`
- Case study: `docs/case-studies/valid-evidence-wrong-ai-claim.md`
- Learning notes: `docs/learning/day-001.md`
- Live execution policy: `docs/decisions/ADR-011-live-execution-policy.md`

## Safety

Documents and model outputs are untrusted data. Extraction and verification do not approve payments. Schema validity is not factual accuracy. Evidence existence is not field support. Live calls remain opt-in. This prototype is not a production security boundary.
