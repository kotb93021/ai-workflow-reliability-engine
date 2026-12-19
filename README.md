# AI Workflow Reliability Engine (AWRE)

AWRE is a local Python project for reliable processing of **synthetic** contract and invoice documents. The intended pipeline is:

Document Ingestion → LLM Extraction → Structured Output Validation → Independent Evidence Verification → Business Rules → Workflow Orchestration → Human Review → Audit Trail

This repository currently contains Day 001 Task 001 foundations only: project structure, requirements, architecture decisions, typed schemas, synthetic fixtures, and unit tests. Ingestion, LLM extraction, evidence verification, workflow orchestration, and an audit trail runtime are **planned, not implemented**.

## Current capabilities

- Typed Pydantic schemas for document metadata, source evidence, contract extraction, invoice extraction, extraction results, and processing status
- Explicit representation of missing or uncertain fields
- Rejection of malformed values, including float monetary amounts
- Deterministic synthetic fixtures with independently specified expected values
- Unit tests for schema validation and fixture integrity

## Not implemented

- Reading PDFs or other binary documents
- LLM extraction or any live external API call
- Independent evidence verification beyond schema rules
- Business-rule execution, workflow orchestration, human-review UI, or persistent audit storage
- Payment initiation or autonomous financial approval

## Requirements

- Python 3.12 or later (verified on this implementation host with CPython 3.12.3)
- A local virtual environment

The original task requested a local Windows/PowerShell environment. The Day 001 Task 001 implementation host was Linux with bash. Commands below are the verified bash/Linux commands. PowerShell was not available on that host and was not verified.

## Setup (Linux / bash, verified)

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -e ".[dev]"
```

If `python3 -m venv .venv` fails because `ensurepip` is missing, create the environment without pip and bootstrap pip into the **local** virtual environment only. Do not change global system packages unless you choose to do so on your own machine.

```bash
python3 -m venv --without-pip .venv
python3 -m pip install --target .venv/lib/python3.12/site-packages pip setuptools wheel
.venv/bin/python3 -m pip install -e ".[dev]"
```

Copy `.env.example` to `.env` only if a later task needs configuration. Leave placeholder values empty until real local secrets are supplied outside version control. Day 001 Task 001 does not use API credentials.

## Tests

```bash
.venv/bin/python3 -m pytest
```

## Documentation

- Requirements: `docs/requirements/requirements.md`
- Architecture: `docs/architecture/overview.md`
- Decisions: `docs/decisions/`
- Verification: `docs/verification/day-001-task-001.md`
- Learning notes: `docs/learning/day-001.md`

## Safety

Documents are untrusted data. The system must not initiate payments or autonomously approve financial transactions. Secrets and sensitive document contents must not be committed.
