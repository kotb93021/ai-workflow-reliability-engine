# ADR-007: Extraction provider design

- Status: Accepted
- Date: 2026-12-20
- Task: Day 001 Task 003

## Context

Extraction must work offline for development and demos, and later support a live Gemini provider. Binding the service to one SDK would make testing and substitution harder. The project owner may have a Gemini API key, but Task 003 does not access it and does not run live requests.

## Decision

- The extraction service depends on a small `ExtractionProvider` protocol.
- Constructor dependency injection supplies the provider.
- Mock is the default provider (`AWRE_PROVIDER=mock`).
- Gemini is an adapter behind the same interface.
- The interface contains no Google SDK types.
- Contract and invoice extraction require an explicit document kind. The service does not classify documents autonomously.
- Live Gemini execution requires `AWRE_ENABLE_LIVE_LLM=true`, `GEMINI_MODEL`, and credentials or an injected client.
- Live failure does not fall back to mock success.
- Mock results are labeled mock-generated and are not labeled as AI results.

## Consequences

- Tests can replace the provider without changing service logic.
- Default local runs stay offline and free.
- A later live smoke test remains a separate, opt-in action.

## Alternatives considered

- Calling Gemini directly from the service: rejected because it couples orchestration to one SDK.
- Automatic fallback from live failure to mock: rejected because it would hide live failures behind false success.
