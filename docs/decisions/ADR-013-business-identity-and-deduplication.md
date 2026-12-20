# ADR-013: Business identity and deduplication

- Status: Accepted (demonstration policy `dedup-policy-v1`, in-memory scope)
- Date: 2026-12-20
- Task: Day 002 Task 002
- Requirements: REQ-008, REQ-019, REQ-021 (also REQ-002, REQ-004, REQ-016)
- Related: ADR-005 (document identity), ADR-012 (business validation policy)

## Context

ADR-005 gives every ingested document a content identity: the SHA-256 of its bytes. That identity detects one thing, an identical file. It does not detect:

- the same invoice exported again in another format (a PDF export has different bytes)
- a re-issued copy with a changed footer or document label
- a corrected invoice that reuses the invoice number with a different amount

Each of these is a real duplicate-payment or conflicting-record risk, and none of them changes a business meaning that a human cares about. Detecting them requires a business identity built from *verified* values. A business identity built from AI-claimed values would let a model error create, or hide, a duplicate.

## Decision

### 1. Two independent identities

| Level | Identity | Source | Detects |
| --- | --- | --- | --- |
| Exact file | SHA-256 of the original bytes | Ingestion metadata (ADR-005) | Identical bytes, regardless of filename |
| Business | `(normalized vendor, normalized invoice identifier)` | Independently verified fields | Same invoice in another file or format, and conflicting re-issues |

Exact-file matching is not business-level deduplication and is never described as such. The content hash is read from ingestion and never recomputed from, or replaced by, extracted fields.

### 2. Verified input only

The service reads values through the REQ-016 verified input gate (`assess_document`). Required verified fields: `vendor_name`, `invoice_id`, `contract_reference`, `currency`, `total_amount`, `invoice_date`. If ingestion failed, extraction failed, any field is missing, contradicted, ambiguous, unverified, or inconsistent, or the document type is wrong, the result is `VERIFICATION_REQUIRED` and nothing is registered.

The identity fields alone would be enough to build a key. The comparison fields are also required because an invoice whose amount or currency cannot be verified cannot be compared reliably, so classifying it as a duplicate or a new invoice would be a guess. A defect that leaves a verified view incomplete is also reported as `VERIFICATION_REQUIRED` (`VERIFIED_VIEW_INCOMPLETE`), not as an unhandled exception. This follows the lesson from Task 001 Mutation B.

### 3. Business identity definition

```
identity = (vendor_key, invoice_key)
vendor_key  = normalize_vendor(vendor_name)       # Unicode NFC, collapse whitespace, casefold
invoice_key = normalize_reference(invoice_id)     # trim, collapse whitespace, case-sensitive
digest      = SHA-256 of canonical JSON ["awre-business-identity-v1", vendor_key, invoice_key]
```

Both normalizers are the ADR-012 functions, reused so that vendor and reference equality mean the same thing in every layer. There is no fuzzy matching: a comma, a legal suffix, or a spelling difference makes a different vendor key. A near match therefore creates a new invoice, not a silent merge, and human review of vendor master data is the appropriate control for that risk.

The amount, currency, contract reference, and invoice date are **not** in the identity. If they were, a re-issued invoice with a different amount would get a different identity and would look new. They are compared after the identity matches.

The JSON encoding of the digest input makes the identity unambiguous across key boundaries (`("a|b","c")` differs from `("a","b|c")`).

### 4. Classification and precedence

First match wins:

1. Idempotency key lookup (ADR-014): replay or `IDEMPOTENCY_CONFLICT`.
2. `VERIFICATION_REQUIRED`: the verified input gate did not pass.
3. `EXACT_FILE_DUPLICATE`: the content hash is already registered. An identical registered file is never a new invoice, whatever its filename. If the registered record carries a different verified identity for the same bytes, the result is `CONFLICTING_DUPLICATE` with `IDENTICAL_FILE_DIFFERENT_VERIFIED_IDENTITY`, because the same bytes cannot legitimately verify to two identities.
4. The business identity is already registered:
   - any compared value differs: `CONFLICTING_DUPLICATE`, listing each field with the existing and the candidate value
   - all compared values are equal: `BUSINESS_DUPLICATE`
5. `NEW_INVOICE`.

`DEDUPLICATION_FAILED` pre-empts all of this when the registry fails.

Compared values: `contract_reference` (reference normalization), `currency` (exact), `total_amount` (exact `Decimal`, so `1250.00` equals `1250.0` and differs from `1250.01`), `invoice_date` (exact ISO date).

### 5. No silent overwrite

- Only `NEW_INVOICE` registers a record.
- Duplicates and conflicts never modify, replace, or delete an existing record.
- The registry itself refuses a second record with an existing identity or content hash (`RecordExistsError`). This holds even if service logic is wrong. Task 002 Mutation A shows this: with identity matching removed, a business duplicate does not become a second record. The registry rejects it and the service reports `DEDUPLICATION_FAILED`. That is safe, but it is the wrong diagnosis, and the tests catch it.

### 6. Registration means "seen"

A record means that a verified invoice identity has been submitted. It is not acceptance, financial approval, or a payment action. An invoice that later fails business validation (`BUSINESS_EXCEPTION`) is still registered, so that a re-submission is recognized as a duplicate. `financial_approval` and `payment_action` are typed `Literal[False]` on every report.

### 7. Independence

`awre.deduplication` imports no provider SDK or adapter, no storage, network, logging, or workflow modules (DUP-019, an AST scan). The registry is an interface with an in-memory implementation. No persistence technology is chosen.

## Alternatives rejected

- **Filename or path equality.** Rejected in ADR-005 and still wrong.
- **Hash only.** Misses re-exports and conflicting re-issues. Observed in Mutation A and in the case study.
- **Identity including the amount.** Hides conflicts.
- **Fuzzy vendor matching.** Hard to explain and easy to exploit. Near matches are routed to people, not merged by code.
- **Identity from AI-claimed values.** A model error could create a false duplicate or hide a real one. Observed in Mutation C.
- **Overwrite on conflict ("last one wins").** Silently destroys the evidence a reviewer needs.

## Consequences

- A re-issued invoice that legitimately corrects an earlier one is reported as a conflict for human review. There is no automatic supersession rule.
- Invoice numbers that differ only by case are different identities. This is a conservative policy choice and can be revisited with a new policy version.
- Vendor identity is only as good as the normalization. This is not production-grade vendor identity matching: it has no vendor master data, tax IDs, or aliases.
- The registry is in memory. Nothing survives a restart. See ADR-014 for the idempotency consequences.
- Any change to identity or comparison semantics requires a new policy version and a requirement update.
