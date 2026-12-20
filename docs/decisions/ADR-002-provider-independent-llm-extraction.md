# ADR-002: Provider-independent LLM extraction interface

- Status: Accepted
- Date: 2026-12-19
- Task: Day 001 Task 001

## Context

Later AWRE stages will extract structured fields from document text. Binding the core system to one vendor SDK would make testing, substitution, and failure handling harder. Day 001 does not implement extraction and must not make live API requests.

`.env.example` reserves `OPENAI_API_KEY` and `OPENAI_MODEL` as placeholders for a possible later adapter. Those names do not select a permanent architecture.

## Decision

- Keep extraction behind a provider-independent interface in `src/awre/extraction/`.
- Core schemas, validation, verification, and workflow code must not import a vendor SDK.
- A future adapter may call a specific provider, but it must translate provider failures into explicit AWRE errors and must never report success when the provider failed.
- Tests for core behavior must be able to run with fixtures and fakes, without network access or credentials.
- Day 001 implements neither the interface runtime nor any adapter.

## Consequences

- Provider choice can change without rewriting schemas.
- Missing credentials remain a configuration state, not a reason to fabricate extraction results.
- Adding an SDK later requires a new task, tests, and evidence.

## Alternatives considered

- Direct OpenAI calls from workflow code: rejected because it couples orchestration to one provider and encourages live calls in unit tests.
- Implementing a mock extractor in Day 001: rejected because the task forbids later-phase implementation.
