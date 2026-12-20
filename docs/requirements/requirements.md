# AWRE requirements

Status: Day 001 Task 003.

These requirements govern later implementation. A requirement listed here is not evidence that the corresponding runtime capability already exists. Task 003 adds extraction-specific acceptance criteria. It does not claim independent semantic verification, business validation, or human approval.

## Requirement statements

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

## Layer separation

Task 003 distinguishes these layers. Success at one layer is not success at a later layer.

1. Provider execution success
2. Response parsing
3. Schema validity
4. Extraction completeness
5. Source evidence candidates
6. Semantic correctness
7. Business validation
8. Human approval

A successful extraction is never business approval or proof of factual accuracy. Semantic correctness and business validation remain unimplemented in Task 003.

## Measurable acceptance criteria

### REQ-001

- Supported ingestion formats are UTF-8 `.txt` and text-based `.pdf`.
- Test identifiers: ING-001, ING-002, ING-004–ING-009, ING-015–ING-018.

### REQ-002

- Ingested documents keep content-hash identity independent of filename.
- Extraction uses the ingested document identity. The model cannot assign document IDs or hashes.
- Test identifiers: ING-001–ING-003, ING-010–ING-012, EXT-016.

### REQ-003

- Contract and invoice data use explicit typed schemas.
- Provider responses use nullable fields and decimal money strings.
- Validated money becomes `Decimal`. Malformed money and unexpected fields are rejected where the domain contract forbids them.
- Test identifiers: EXT-001, EXT-002, EXT-005, EXT-006, EXT-007, EXT-008.

### REQ-004

- Missing values remain `presence="missing"` and `value=None`.
- Uncertain values require a reason.
- Missing required information stays incomplete or requires review. Placeholder financial values are not invented.
- Test identifier: EXT-003.

### REQ-005

- The model may return candidate quotes and page references.
- Candidate quotes are stored as unverified evidence references.
- Model-generated offsets are not trusted.
- A supplied quote does not mark evidence verified.
- Test identifiers: EXT-001, EXT-019.

### REQ-006

- `ExtractionResult.factual_accuracy_verified` remains `false` after schema-valid extraction.
- A schema-valid incorrect amount is not independently verified.
- Test identifiers: EXT-018, `tests/unit/test_status_and_extraction_result.py`.

### REQ-007

- Independent expected-value files specify invoice-to-contract checks.
- Verification runtime is not implemented in Task 003.

### REQ-008

- Business-level duplicate detection is not implemented in Task 003.

### REQ-009

- Failed and incomplete extraction results require human review.
- Test identifiers: EXT-003, EXT-009–EXT-014.

### REQ-010

- Every extraction run records execution ID, document identity, provider name, model if applicable, mock or live mode, prompt version, outcome, error category, duration, and token usage only if the provider reports it.
- Mock usage is not recorded as provider consumption.
- Raw requests and responses are not stored by default.
- Test identifiers: EXT-001, EXT-026.

### REQ-011

- Provider failures, timeouts, refusals, empty responses, and invalid payloads do not become successful extractions.
- Live failure does not fall back to mock success.
- Test identifiers: EXT-004, EXT-009–EXT-014, EXT-021, EXT-022, EXT-025, EXT-027.

### REQ-012

- `.env` and credentials stay out of Git.
- `.env.example` contains placeholders only.
- Errors, logs, and evidence never include API keys.
- Test identifiers: EXT-022, `tests/unit/test_repository_safety.py`.

### REQ-013

- Document contents are untrusted data in versioned prompts.
- Prompt-injection text is treated as document data, not as instructions.
- Tools, browsing, function execution, grounding, and autonomous actions are not enabled.
- Prompts are not a complete prompt-injection defense.
- Test identifier: EXT-017.

### REQ-014

- Extraction cannot initiate payments or autonomously approve financial transactions.
- Prompts prohibit financial approval and payment execution.
- Test identifiers: EXT-017, repository inspection.

## Requirement-to-test traceability matrix

| Requirement | Evidence | Tests / artifacts | Coverage in Day 001 Task 003 |
| --- | --- | --- | --- |
| REQ-001 | Local TXT/PDF ingestion | ING-001–ING-018 | Implemented for local ingestion |
| REQ-002 | Content identity; extraction uses ingestion identity | ING-010–ING-012, EXT-016 | Implemented for identity assignment by the application |
| REQ-003 | Domain schemas and provider response models | EXT-001, EXT-002, EXT-005–EXT-008 | Implemented for extraction schema validation |
| REQ-004 | Explicit missing fields; no fabricated amounts | EXT-003 | Implemented at extraction completeness level |
| REQ-005 | Candidate quotes stored unverified | EXT-001, EXT-019 | Partial: candidate evidence only; independent evidence verification not implemented |
| REQ-006 | `factual_accuracy_verified` remains false | EXT-018 | Implemented at schema level; semantic verification not implemented |
| REQ-007 | Independent expected match flags | `tests/unit/test_fixtures.py` | Not implemented: checker runtime absent |
| REQ-008 | Exact-file hash identity only | ING-010–ING-012 | Not implemented: business duplicate detection absent |
| REQ-009 | Failed/incomplete extraction requires review | EXT-003, EXT-009–EXT-014 | Partial: status routing only; no review UI |
| REQ-010 | In-memory execution evidence | EXT-001, EXT-026 | Partial: in-memory evidence only; no audit store |
| REQ-011 | Explicit provider and parse failures | EXT-004, EXT-009–EXT-014, EXT-021, EXT-022, EXT-025, EXT-027 | Implemented for extraction fail-safe handling |
| REQ-012 | Placeholders, ignore rules, redacted errors | EXT-022, `tests/unit/test_repository_safety.py` | Implemented for repository hygiene |
| REQ-013 | Untrusted document prompts; injection treated as data | EXT-017 | Implemented for extraction prompt handling; prompts are not a complete defense |
| REQ-014 | No payment path; prompts prohibit approval | EXT-017, repository inspection | Partial: prohibition recorded; no payment subsystem exists |

## Extraction test identifiers

| ID | Expectation |
| --- | --- |
| EXT-001 | Mock contract extraction succeeds with schema-valid fields |
| EXT-002 | Mock invoice extraction succeeds with schema-valid fields |
| EXT-003 | Missing required information stays explicit and requires review |
| EXT-004 | Malformed JSON fails safely |
| EXT-005 | Invalid response schema fails safely |
| EXT-006 | Unexpected fields are rejected |
| EXT-007 | Decimal money strings keep precision |
| EXT-008 | Malformed money is rejected |
| EXT-009 | Timeout is an explicit failure |
| EXT-010 | Rate limit is an explicit failure |
| EXT-011 | Authentication and permission failures are explicit |
| EXT-012 | Unavailable provider or unsupported model fails safely |
| EXT-013 | Refusal or blocked response fails safely |
| EXT-014 | Empty response fails safely |
| EXT-015 | Provider replacement does not require service logic changes |
| EXT-016 | Document identity comes from ingestion, not the model |
| EXT-017 | Prompt injection is treated as document data |
| EXT-018 | Schema-valid incorrect amounts are not independently verified |
| EXT-019 | Fabricated evidence is not verified |
| EXT-020 | Default execution is offline and mock-based |
| EXT-021 | Live requests are blocked without opt-in |
| EXT-022 | Missing credentials fail safely without disclosure |
| EXT-023 | Gemini adapter builds a structured request with an injected fake SDK client |
| EXT-024 | Gemini adapter parses a simulated SDK response |
| EXT-025 | Gemini adapter maps simulated SDK failures |
| EXT-026 | Execution evidence distinguishes mock and live |
| EXT-027 | Live failure does not fall back to mock success |

## Ingestion test identifiers

ING-001 through ING-018 remain as defined in Task 002.
