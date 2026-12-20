# ADR-011: Live execution policy

- Status: Accepted
- Date: 2026-12-20
- Task: Day 001 Task 005

## Context

The owner may later run a live Gemini smoke test. Live execution uses credentials and can incur cost. A successful API response is not proof that extracted values match the source document.

## Decision

Live Gemini execution remains opt-in and separate from the offline foundation gate.

Required conditions:

- explicit `--live` flag
- `AWRE_ENABLE_LIVE_LLM=true`
- `GEMINI_API_KEY` from local configuration
- explicit `GEMINI_MODEL`

Additional rules:

- One synthetic fixture.
- At most one generation request.
- No retries.
- No mock fallback.
- Bounded input and output.
- No secret or header disclosure.
- No real customer data.
- No autonomous actions.
- The smoke test runs ingestion, extraction, evidence verification, and semantic verification.
- A successful API response does not pass if required semantic verification fails.
- Token usage is reported only if the provider reports it. Cost is not fabricated.
- Ordinary tests and demos stay offline.

Task 005 prepares the smoke test and verifies orchestration offline with an injected provider. It does not execute the live request.

## Consequences

- GATE-008 can pass when the adapter and smoke-test guards are prepared.
- GATE-009 remains PENDING until a real live run is executed and recorded.
- Offline demos remain reproducible without paid services.

## Alternatives considered

- Treating a live API success as foundation success: rejected because semantic verification can still fail.
- Falling back to mock after live failure: rejected because it creates false success.
