# AI Workflow Reliability Engine (AWRE)

AWRE is a local Python project for reliable processing of **synthetic** contract and invoice documents. The intended pipeline is:

Document Ingestion → LLM Extraction → Structured Output Validation → Independent Evidence Verification → Business Rules → Workflow Orchestration → Human Review → Audit Trail

This repository currently contains Day 001 foundations, local ingestion, offline extraction, and independent evidence verification for documented synthetic layouts. Business validation, workflow orchestration, and persistent audit storage are **planned, not implemented**. Live Gemini verification is **pending**.

## Current capabilities

- Typed Pydantic schemas and explicit missing/uncertain fields
- Local ingestion of UTF-8 TXT and text-based PDF files
- SHA-256 content identity independent of filename
- Provider-independent extraction with a deterministic mock provider
- Gemini adapter using the official `google-genai` SDK, disabled unless live execution is explicitly enabled
- Independent verification of evidence existence and, where documented layouts support it, whether that evidence supports the claimed field
- Offline unit and integration tests

## Not implemented

- Live Gemini verification
- Business-rule execution, workflow orchestration, human-review UI, or persistent audit storage
- Cross-document invoice-to-contract checks
- Payment initiation or autonomous financial approval
- General semantic understanding or universal hallucination detection
- Production security claims

## Requirements

- Python 3.12 or later (verified on this implementation host with CPython 3.12.3)
- Runtime packages pinned in `pyproject.toml`: `pydantic==2.14.4`, `pypdf==7.4.2`, `google-genai==3.12.0`

The original task requested a local Windows/PowerShell environment. The Day 001 implementation hosts were Linux with bash. Windows and PowerShell were not verified.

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

Linux / bash:

```bash
.venv/bin/python3 -m pytest
.venv/bin/python3 scripts/offline_extract_demo.py
.venv/bin/python3 scripts/offline_verification_demo.py
```

Windows PowerShell, documented but not verified on this host:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe scripts\offline_extract_demo.py
.\.venv\Scripts\python.exe scripts\offline_verification_demo.py
```

The verification demo uses simulated provider output. A verified outcome is not financial approval.

## Live Gemini smoke test

Status: **PREPARED — LIVE VERIFICATION PENDING.**

The smoke test is not run by the ordinary test suite. It requires an explicit `--live` flag, `AWRE_ENABLE_LIVE_LLM=true`, `GEMINI_API_KEY`, and `GEMINI_MODEL`. It performs at most one generation request and does not fall back to mock results.

Linux / bash:

```bash
export AWRE_ENABLE_LIVE_LLM=true
export GEMINI_MODEL=gemini-3.8-flash
# GEMINI_API_KEY must already be present in the environment or in an ignored .env file.
.venv/bin/python3 scripts/gemini_smoke_test.py --live
```

Windows PowerShell, documented but not verified on this host:

```powershell
$env:AWRE_ENABLE_LIVE_LLM = "true"
$env:GEMINI_MODEL = "gemini-3.8-flash"
# GEMINI_API_KEY must already be present in the environment or in an ignored .env file.
.\.venv\Scripts\python.exe scripts\gemini_smoke_test.py --live
```

Do not put a real key in Git, chat, or command output. Official Gemini docs list a free tier for `gemini-3.8-flash`; this repository does not enable billing.

## Documentation

- Requirements: `docs/requirements/requirements.md`
- Architecture: `docs/architecture/overview.md`
- Decisions: `docs/decisions/`
- Verification: `docs/verification/day-001-task-004.md`
- Case study: `docs/case-studies/valid-evidence-wrong-ai-claim.md`
- Learning notes: `docs/learning/day-001.md`

## Safety

Documents and model outputs are untrusted data. Extraction and verification do not approve payments. Schema validity is not factual accuracy. Evidence existence is not field support. Prompts are not a complete prompt-injection defense. This prototype is not a production security boundary.
