# ADR-003: Separation of schema validation, evidence verification, and business validation

- Status: Accepted
- Date: 2026-12-19
- Task: Day 001 Task 001

## Context

A payload can match a schema and still be factually wrong, internally inconsistent, or unacceptable under business policy. Treating one check as proof of the others would hide discrepancies such as amount or currency mismatches.

## Decision

Keep three distinct checks:

1. **Schema validation** — types, required structure, explicit missing values, and rejection of malformed input.
2. **Independent evidence verification** — compare extracted amounts, currencies, vendor identities, and contract references with source evidence.
3. **Business validation** — flag duplicates, inconsistencies, and policy violations, then route review cases.

Day 001 implements schema types and independent fixture expectations only. Evidence verification and business-rule runtimes remain planned.

`ExtractionResult.factual_accuracy_verified` defaults to false so schema acceptance cannot be mistaken for factual proof.

## Consequences

- Passing unit tests for schemas does not mean a document is accurate.
- Later stages need their own tests and evidence.
- Review routing can trigger from verification or business rules even when the schema is valid.

## Alternatives considered

- One combined "validator" that both parses and approves: rejected because it collapses distinct failure modes.
- Using LLM self-checks as the only verification: rejected because the extractor cannot be the sole judge of its own output.
