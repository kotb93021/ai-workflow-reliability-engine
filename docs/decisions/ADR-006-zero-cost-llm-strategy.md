# ADR-006: Zero-cost LLM strategy

- Status: Accepted
- Date: 2026-12-20
- Task: Day 001 Task 002

## Context

AWRE needs a development and demonstration workflow that can run without paid API usage. Later extraction will need a provider-independent interface, as recorded in ADR-002. Task 002 does not implement LLM providers and does not request or access API credentials.

## Decision

Planned provider roles:

- **Gemini**: intended primary live provider for a later task.
- **Mock provider**: required for deterministic testing, local development, and demos at zero API cost.
- **OpenAI**: optional future provider.
- **Ollama**: optional future local provider.

Task 003 implements the mock provider and a Gemini adapter. Default execution remains mock and offline. Live Gemini requests require explicit opt-in and were not executed in Task 003.

`.env.example` now includes mock/live Gemini configuration placeholders. Secrets stay empty in that file.

## Consequences

- Developers can run the current suite without credentials or paid APIs.
- A later extraction task must keep a mock provider so tests and demos stay deterministic and free.
- Live Gemini, OpenAI, or Ollama work requires a separate task, credential handling, and evidence.

## Alternatives considered

- Implementing a live provider in Task 002: rejected because this task is ingestion only.
- Requiring paid API access for local development: rejected because the project must support a zero-API-cost workflow.
