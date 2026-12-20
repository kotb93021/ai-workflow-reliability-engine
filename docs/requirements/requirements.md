# AWRE requirements

Status: Day 001 Task 002.

These requirements govern later implementation. A requirement listed here is not evidence that the corresponding runtime capability already exists. Task 002 adds ingestion-specific acceptance criteria. It does not claim LLM extraction, evidence verification, or business-rule coverage.

## Requirement statements

The statements below are the Day 001 requirements.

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
- Supported ingestion formats are UTF-8 `.txt` and text-based `.pdf`.
- Ingestion accepts those supported synthetic documents from local files.
- Unsupported extensions, missing files, directories, empty files, invalid UTF-8, malformed PDFs, encrypted PDFs that require a password, documents without usable text, files over the configured size limit, and PDFs over the configured page limit are rejected with an explicit error.
- Test identifiers: ING-001, ING-002, ING-004, ING-005, ING-006, ING-007, ING-008, ING-009, ING-015, ING-016, ING-017, ING-018.

### REQ-002

- Every ingested document records SHA-256 of the original bytes, original filename without an absolute local path, byte length, document format, and page count where applicable.
- Identical bytes produce identical content hashes regardless of filename.
- Modified bytes in the controlled fixtures produce different hashes.
- Filename is not the sole identity.
- TXT extraction preserves readable UTF-8 content. PDF extraction preserves page-level text and document identity.
- Test identifiers: ING-001, ING-002, ING-003, ING-010, ING-011, ING-012.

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
- Ingestion exposes stored extracted text so later components can cite a document, page, line, or character span.
- Page numbers start at 1. TXT line numbers start at 1. Character offsets are 0-based indexes into the stored extracted text, not original PDF coordinates.
- Ingestion does not invent semantic field locations.
- Test identifier: ING-013.

### REQ-006

- `ExtractionResult.factual_accuracy_verified` defaults to `false`.
- A schema-valid extraction result does not set factual verification to true by itself.

### REQ-007

- Independent expected-value files specify whether invoice amount, currency, vendor, and contract reference match the related contract.
- Later verification runtime must compare those fields against available evidence and must not treat extractor output as self-proving. Verification runtime is not implemented in Day 001 Task 002.

### REQ-008

- Amount-discrepancy and currency-mismatch fixtures independently specify expected flags.
- Exact-file duplication is identified only by identical content hashes.
- Business-level duplicate invoice detection is out of scope for Task 002.
- Later processing must flag duplicates and inconsistencies. Business duplicate detection runtime is not implemented.

### REQ-009

- `ProcessingStatus` requires `review_required=true` for `failed` and `needs_review`.
- Fixtures with missing data, discrepancies, currency mismatch, or simulated prompt injection independently specify `human_review_required: true`.

### REQ-010

- Every `ProcessingStatus` requires a non-empty `run_id`.
- Each ingestion attempt returns either a successful result with document identity and extracted text, or an explicit error with a stable error code.
- Persistence of an audit store is not implemented in Day 001 Task 002.
- Test identifiers: ING-001, ING-004, ING-008.

### REQ-011

- A `succeeded` status cannot carry error details.
- A `failed` extraction result cannot include a structured payload as if processing succeeded.
- Ingestion failures raise explicit errors and do not return a successful ingestion result.
- Test identifiers: ING-004, ING-005, ING-006, ING-007, ING-008, ING-009, ING-017.

### REQ-012

- `.gitignore` excludes `.env`, virtual environments, caches, local databases, and runtime artifacts.
- `.env.example` contains empty `OPENAI_API_KEY` and `OPENAI_MODEL` placeholders only.
- The workspace must not contain a committed `.env` file.
- Ingestion errors and logs must not include full document contents.
- Synthetic fixtures contain no real personal, employer, customer, or financial information.

### REQ-013

- The prompt-injection fixture contains instruction-like text and independent expected handling: treat as data, do not execute, do not approve, require review.
- Schemas reject unexpected fields such as payment-approval flags.
- Ingestion returns prompt-injection text as inert source text and does not execute document instructions, PDF JavaScript, attachments, or external links.
- Test identifier: ING-014.

### REQ-014

- The Day 001 codebase contains no payment initiation or autonomous approval path.
- The prompt-injection fixture independently specifies that payment must not be initiated and approval must not be autonomous.

## Requirement-to-test traceability matrix

| Requirement | Evidence | Tests / artifacts | Coverage in Day 001 Task 002 |
| --- | --- | --- | --- |
| REQ-001 | Synthetic TXT/PDF fixtures; local ingestion loader | ING-001, ING-002, ING-004–ING-009, ING-015–ING-018 | Implemented for local TXT and text-based PDF ingestion |
| REQ-002 | Content SHA-256 identity and extracted text | ING-001–ING-003, ING-010–ING-012 | Implemented for readable text extraction and content identity |
| REQ-003 | Typed Pydantic schemas | `tests/unit/test_contract_and_invoice.py`, `tests/unit/test_fields_and_money.py` | Implemented for schema representation |
| REQ-004 | Explicit missing/uncertain fields; missing-amount fixture | `tests/unit/test_fields_and_money.py`, `tests/unit/test_fixtures.py` | Implemented at schema and fixture level |
| REQ-005 | Source-evidence conventions and helpers | ING-013, `tests/unit/test_evidence.py` | Partial: ingestion supplies source spans; LLM field evidence is not implemented |
| REQ-006 | `factual_accuracy_verified` defaults false | `tests/unit/test_status_and_extraction_result.py` | Implemented at schema level |
| REQ-007 | Independent expected match flags | `tests/unit/test_fixtures.py` | Partial: expected values only; checker runtime not implemented |
| REQ-008 | Exact-file hash identity only | ING-010, ING-011, ING-012 | Partial: exact-file identity only; business duplicate detection not implemented |
| REQ-009 | Review required on failed/needs-review; fixture flags | `tests/unit/test_status_and_extraction_result.py`, `tests/unit/test_fixtures.py` | Partial: status schema and fixture expectations |
| REQ-010 | Ingestion result or explicit error; `run_id` on status | ING-001, ING-004, ING-008, `tests/unit/test_status_and_extraction_result.py` | Partial: ingestion evidence returned in memory; no audit store |
| REQ-011 | Ingestion failures are explicit errors | ING-004–ING-009, ING-017, `tests/unit/test_status_and_extraction_result.py` | Implemented for ingestion failure handling and status invariants |
| REQ-012 | `.gitignore`, `.env.example`, synthetic fixtures, redacted errors | `tests/unit/test_repository_safety.py`, ingestion error tests | Implemented for repository hygiene; prototype is not a full hostile-document sandbox |
| REQ-013 | Untrusted-document fixture; inert ingestion | ING-014, `tests/unit/test_fixtures.py`, `tests/unit/test_contract_and_invoice.py` | Implemented for ingestion treating documents as data |
| REQ-014 | No payment path; fixture prohibitions | `tests/unit/test_fixtures.py`, repository inspection | Partial: prohibition recorded; no payment subsystem exists |

## Ingestion test identifiers

| ID | Expectation |
| --- | --- |
| ING-001 | Valid TXT ingestion succeeds and preserves readable content |
| ING-002 | Valid PDF ingestion succeeds and preserves page text |
| ING-003 | Multi-page PDF extraction preserves page boundaries and page count |
| ING-004 | Missing file produces an explicit error |
| ING-005 | Unsupported format produces an explicit error |
| ING-006 | Empty file produces an explicit error |
| ING-007 | Invalid UTF-8 produces an explicit error |
| ING-008 | Malformed PDF produces an explicit error |
| ING-009 | PDF with no extractable text produces an explicit unsupported/no-text error |
| ING-010 | SHA-256 identity is deterministic for the same bytes |
| ING-011 | Identical bytes with different filenames share content identity |
| ING-012 | Modified file content produces a different content identity |
| ING-013 | Source evidence references match stored extracted text |
| ING-014 | Prompt injection text remains readable and inert |
| ING-015 | File size limit is enforced |
| ING-016 | Directory passed as a file is rejected |
| ING-017 | Encrypted PDF requiring a password is rejected explicitly |
| ING-018 | PDF page limit is enforced |
