# ADR-010: Verification abstention policy

- Status: Accepted
- Date: 2026-12-20
- Task: Day 001 Task 004

## Context

Financial-adjacent documents can contain conflicting totals, repeated amounts, ambiguous number formats, missing labels, or instruction-like text. Forcing a verified verdict when evidence is insufficient would hide the uncertainty.

## Decision

When deterministic verification is not supported, the system abstains.

Field statuses include `AMBIGUOUS`, `UNVERIFIABLE`, `MISSING`, `EVIDENCE_NOT_FOUND`, and `EVIDENCE_MISMATCH` in addition to `VERIFIED` and `CONTRADICTED`.

Abstention cases include:

- conflicting total or currency labels
- duplicate labels with different values
- missing required labels or values
- unrecognized layouts
- ambiguous monetary formatting such as `1.250,00`
- bare currency symbols treated as unique currency identifiers
- repeated quotes whose meaning is unclear
- evidence claimed on the wrong or nonexistent page

A confirmed contradiction and an inability to establish correctness use distinct reason codes. Both require review for required fields.

Document outcomes:

- `VERIFIED_WITHIN_SUPPORTED_SCOPE` only when every required field in documented scope is `VERIFIED`
- `REVIEW_REQUIRED` when any required field is not `VERIFIED`
- `VERIFICATION_FAILED` when extraction failed or identity, hash, type, or page boundaries do not match

A verified outcome is not financial approval.

## Consequences

- Missing, contradictory, ambiguous, unsupported, or unverifiable required fields cannot produce a fully verified outcome.
- Normalization stays limited to documented whitespace and money formats.
- The system does not convert currencies and does not invent source spans.

## Alternatives considered

- Choose the first matching total when labels conflict: rejected because that forces a verdict without unique evidence.
- Treat extraction success as verification success: rejected because schema validity is not source support.
