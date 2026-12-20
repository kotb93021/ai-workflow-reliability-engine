# ADR-009: Independent semantic verification

- Status: Accepted
- Date: 2026-12-20
- Task: Day 001 Task 004

## Context

A schema-valid extraction can still be wrong. A candidate quote can exist in the source and still support the wrong field, the wrong page, or the wrong document. The extractor cannot be the sole judge of its own output.

## Decision

Verification is independent of the provider:

- The service receives the original ingested document, the extraction result, and the applicable rules.
- Document identity, content hash, document type, and page boundaries are checked before field verification.
- Model-supplied document identifiers, quotes, pages, and offsets are untrusted.
- Quotes are located independently in stored extracted text. Offsets are derived in application code.
- Source values are parsed from documented labels. Expected source values are not derived from the model extraction.
- Field meaning is checked. A subtotal quote does not verify a total. A numeric substring does not support a longer amount.
- Original extracted values are not mutated. Independently observed source values stay distinct from the AI claim.

Supported deterministic scope for this task:

- Invoice: identifier, vendor, contract reference, currency, total
- Contract: identifier, vendor, currency, agreed amount

This is not general semantic understanding and not a universal hallucination detector.

## Consequences

- Extraction success does not satisfy the verification gate.
- Evidence existence is necessary and not sufficient.
- Unsupported layouts abstain instead of guessing.
- Business validation and human approval remain separate later layers.

## Alternatives considered

- Accept any field whose quote exists: rejected because a genuine quote can support the wrong field.
- Trust model offsets or document IDs: rejected because those values are untrusted.
