# ADR-001: Python project structure and dependency management

- Status: Accepted
- Date: 2026-12-19
- Task: Day 001 Task 001

## Context

AWRE needs a small, inspectable Python layout that can grow into ingestion, extraction, validation, workflows, and persistence without introducing unused frameworks.

The Day 001 implementation host had CPython 3.12.3, `pip`, and `python3 -m venv --without-pip`. The system package that provides `ensurepip` was not installed. Global system configuration was left unchanged.

## Decision

- Use a `src/awre/` package layout.
- Declare dependencies in `pyproject.toml`.
- Manage packages in a local `.venv`.
- Pin only versions verified on the implementation host:
  - runtime: `pydantic==2.14.4`
  - runtime, added in Task 002 after compatibility check: `pypdf==7.4.2`
  - runtime, added in Task 003 after compatibility check: `google-genai==3.12.0`
  - development: `pytest==9.2.0`
  - build backend constraint used for packaging metadata: `setuptools==84.2.1`
- Keep runtime dependencies minimal. Day 001 needs Pydantic for schemas, pypdf for text-based PDF ingestion, and pytest for tests.
- Do not add web frameworks, ORM layers, or LLM SDKs until a later task requires them.

## Consequences

- Contributors install into `.venv` and run tests with that interpreter.
- Unpinned transitive packages may still be resolved by pip; direct dependencies used by this task are pinned to verified versions.
- Machines without `ensurepip` need a local bootstrap path that does not modify global packages.

## Alternatives considered

- A flat module layout: rejected because later packages need clear boundaries.
- Adding FastAPI, SQLAlchemy, or an LLM SDK now: rejected as unnecessary for Day 001.
