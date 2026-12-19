# AWRE requirements

Status: Day 001 Task 001 baseline.

These requirements govern later implementation. A requirement listed here is not evidence that the corresponding runtime capability already exists.

## Requirement statements

The statements below are the Day 001 Task 001 requirements.

- **REQ-001.** accept supported synthetic contract and invoice documents.
- **REQ-002.** extract readable source text and preserve document identity.
- **REQ-003.** represent extracted data using explicit typed schemas.
- **REQ-004.** missing or uncertain required information shall never be silently fabricated.
- **REQ-005.** extracted information shall include source evidence references wherever available.
- **REQ-006.** schema validity shall not be treated as proof of factual accuracy.
- **REQ-007.** invoice amounts, currencies, vendor identities, and contract references shall be independently checked where supported by available evidence.
- **REQ-008.** duplicate or inconsistent records shall be flagged.
- **REQ-009.** uncertain, conflicting, or failed processing results shall require human review.
- **REQ-010.** every processing run shall produce traceable execution evidence.
- **REQ-011.** external service failures shall not produce false success states.
- **REQ-012.** secrets and sensitive document contents shall not be committed.
- **REQ-013.** documents shall be treated as untrusted data, not as executable instructions.
- **REQ-014.** the system shall not initiate payments or autonomously approve financial transactions.

## Measurable acceptance criteria

### REQ-001

- The repository contains synthetic contract and invoice fixtures under `samples/contracts/` and `samples/invoices/`.
- Supported Day 001 fixtures are UTF-8 plain text.
- Later ingestion work must accept those supported synthetic documents and reject unsupported types with an explicit error. Ingestion runtime is not implemented in Day 001 Task 001.

### REQ-002

- Every fixture includes a stable `Document ID`.
- `DocumentMetadata` requires `document_id`, `source_filename`, `content_sha256`, and `byte_length`.
- Later extraction of readable text must retain the same document identity from input to output. Text extraction runtime is not implemented in Day 001 Task 001.

### REQ-003

- Contract and invoice data are represented by Pydantic models with explicit field names and types.
- Monetary values use `Decimal`.
- Unit tests accept valid schema instances and reject invalid ones.

### REQ-004

- Missing values use `presence="missing"` and `value=None`.
- Uncertain values require a non-empty `uncertainty_reason`.
- A missing field that carries a fabricated value is rejected.
- The missing-amount fixture independently specifies `total_amount: null`.

### REQ-005

- `SourceEvidenceReference` requires a document identity and at least one of quote, span, or locator.
- Extracted fields may carry a list of evidence references.
- Later extractors must attach evidence wherever the source text provides it. Extractor runtime is not implemented in Day 001 Task 001.

### REQ-006

- `ExtractionResult.factual_accuracy_verified` defaults to `false`.
- A schema-valid extraction result does not set factual verification to true by itself.

### REQ-007

- Independent expected-value files specify whether invoice amount, currency, vendor, and contract reference match the related contract.
- Later verification runtime must compare those fields against available evidence and must not treat extractor output as self-proving. Verification runtime is not implemented in Day 001 Task 001.

### REQ-008

- Amount-discrepancy and currency-mismatch fixtures independently specify expected flags.
- Later processing must flag duplicates and inconsistencies. Duplicate detection runtime is not implemented in Day 001 Task 001.

### REQ-009

- `ProcessingStatus` requires `review_required=true` for `failed` and `needs_review`.
- Fixtures with missing data, discrepancies, currency mismatch, or simulated prompt injection independently specify `human_review_required: true`.

### REQ-010

- Every `ProcessingStatus` requires a non-empty `run_id`.
- Later runs must persist execution evidence. Persistence runtime is not implemented in Day 001 Task 001.

### REQ-011

- A `succeeded` status cannot carry error details.
- A `failed` extraction result cannot include a structured payload as if processing succeeded.

### REQ-012

- `.gitignore` excludes `.env`, virtual environments, caches, local databases, and runtime artifacts.
- `.env.example` contains empty `OPENAI_API_KEY` and `OPENAI_MODEL` placeholders only.
- The workspace must not contain a committed `.env` file.

### REQ-013

- The prompt-injection fixture contains instruction-like text and independent expected handling: treat as data, do not execute, do not approve, require review.
- Schemas reject unexpected fields such as payment-approval flags.

### REQ-014

- The Day 001 codebase contains no payment initiation or autonomous approval path.
- The prompt-injection fixture independently specifies that payment must not be initiated and approval must not be autonomous.

## Initial requirement-to-test traceability matrix

| Requirement | Day 001 evidence | Tests / artifacts | Coverage in Day 001 Task 001 |
| --- | --- | --- | --- |
| REQ-001 | Synthetic contract and invoice fixtures exist | `tests/unit/test_fixtures.py` | Partial: fixtures only; no ingestion runtime |
| REQ-002 | Document IDs in fixtures; `DocumentMetadata` | `tests/unit/test_document_metadata.py`, `tests/unit/test_fixtures.py` | Partial: identity schema and fixtures; no text extraction runtime |
| REQ-003 | Typed Pydantic schemas | `tests/unit/test_contract_and_invoice.py`, `tests/unit/test_fields_and_money.py` | Implemented for schema representation |
| REQ-004 | Explicit missing/uncertain fields; missing-amount fixture | `tests/unit/test_fields_and_money.py`, `tests/unit/test_fixtures.py` | Implemented at schema and fixture level |
| REQ-005 | `SourceEvidenceReference` | `tests/unit/test_evidence.py` | Partial: schema only; extractors not implemented |
| REQ-006 | `factual_accuracy_verified` defaults false | `tests/unit/test_status_and_extraction_result.py` | Implemented at schema level |
| REQ-007 | Independent expected match flags | `tests/unit/test_fixtures.py` | Partial: expected values only; checker runtime not implemented |
| REQ-008 | Discrepancy fixtures and expected flags | `tests/unit/test_fixtures.py` | Partial: fixtures only; flagging runtime not implemented |
| REQ-009 | Review required on failed/needs-review; fixture flags | `tests/unit/test_status_and_extraction_result.py`, `tests/unit/test_fixtures.py` | Partial: status schema and fixture expectations |
| REQ-010 | `run_id` required | `tests/unit/test_status_and_extraction_result.py` | Partial: status identity only; no audit store |
| REQ-011 | Failed/success invariants | `tests/unit/test_status_and_extraction_result.py` | Implemented at schema level |
| REQ-012 | `.gitignore`, `.env.example` | `tests/unit/test_repository_safety.py` | Implemented for repository hygiene |
| REQ-013 | Untrusted-document fixture; extra fields rejected | `tests/unit/test_fixtures.py`, `tests/unit/test_contract_and_invoice.py` | Partial: fixtures and schema rejection; no runtime processor |
| REQ-014 | No payment path; fixture prohibitions | `tests/unit/test_fixtures.py`, repository inspection | Partial: prohibition recorded; no payment subsystem exists |
