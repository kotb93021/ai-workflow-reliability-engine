# ADR-004: Human oversight and fail-safe processing

- Status: Accepted
- Date: 2026-12-19
- Task: Day 001 Task 001

## Context

AWRE will process financial-adjacent documents. Uncertain, conflicting, incomplete, or failed results can cause harm if the system guesses, continues, or reports success. Documents may also contain instruction-like text.

## Decision

- Missing or uncertain required information is represented explicitly and is never silently fabricated.
- Failed processing cannot be recorded as `succeeded`.
- `failed` and `needs_review` states require human review.
- Documents are untrusted data. Instruction-like text in a document must not change control flow.
- External service failures produce explicit failure or review states, not success.
- The system shall not initiate payments or autonomously approve financial transactions.
- Irreversible or externally visible actions require human approval.

Day 001 encodes these rules in requirements, schemas, fixtures, and agent instructions. It does not implement a review UI or workflow engine.

## Consequences

- Later automation must stop or route to review instead of inventing values or approving work.
- A green schema validation result is not authorization to pay, post, or close a case.
- Operators remain responsible for irreversible actions.

## Alternatives considered

- Auto-approve when required fields are present: rejected because presence is not verification.
- Best-effort continuation after provider failure: rejected because it can create false success states.
