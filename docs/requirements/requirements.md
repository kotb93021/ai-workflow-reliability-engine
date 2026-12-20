# AWRE requirements

Status: Day 001 Task 005.

These requirements govern later implementation. A requirement listed here is not evidence that the corresponding runtime capability already exists. Task 005 adds foundation-pipeline acceptance criteria and end-to-end test identifiers. It does not claim business validation, human approval, or live Gemini verification.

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
- **REQ-015.** local configuration shall be loaded deterministically from the process environment and an ignored local `.env` file, without leaking secrets and without silently accepting malformed configuration.
- **REQ-016.** business validation shall run only on a contract and an invoice whose source verification evidence is present, consistent, and complete; all other inputs shall be blocked or rejected, never evaluated.
- **REQ-017.** business validation shall check, for a verified contract and invoice pair, the contract reference, vendor identity, currency, contractual amount, and required-information completeness under a documented, versioned demonstration policy.
- **REQ-018.** business validation results shall be structured, traceable to verification evidence, distinguish extraction reliability problems from business exceptions, preserve original extracted values, and never approve or pay.
- **REQ-019.** duplicate detection shall use only independently verified values. It shall distinguish exact file duplicates (identical ingested content hash) from business-level duplicates (same documented business identity), and shall flag records that share a business identity but carry conflicting verified data. Missing or unverifiable identity information shall require review.
- **REQ-020.** invoice submissions shall be idempotent under an explicit idempotency key and a documented canonical request fingerprint. Replays shall return the original result without a second registry mutation, key reuse with a different request shall be an explicit conflict, and existing records shall never be silently overwritten.
- **REQ-021.** deduplication shall record traceable audit evidence, handle registry failures explicitly without producing a false success, remain independent of LLM providers and storage technology, and never approve or pay.

## Layer separation

Task 004 distinguishes these layers. Success at one layer is not success at a later layer.

1. Provider execution success
2. Response parsing
3. Schema validity
4. Extraction completeness
5. Source evidence existence
6. Evidence support for the claimed field
7. Business validation
8. Human approval

A verified field is never an approved financial transaction. Business validation (layer 7) is implemented for the documented demonstration policy in Day 002 Task 001 (REQ-016 to REQ-018). Human approval (layer 8) remains unimplemented.

Verification in this task checks evidence existence and, where deterministic verification is supported, whether that evidence supports the claimed field value. It is not a universal hallucination detector and it does not provide general semantic understanding.

## Measurable acceptance criteria

### REQ-001

- Supported ingestion formats are UTF-8 `.txt` and text-based `.pdf`.
- Test identifiers: ING-001, ING-002, ING-004–ING-009, ING-015–ING-018.

### REQ-002

- Ingested documents keep content-hash identity independent of filename.
- Extraction uses the ingested document identity. The model cannot assign document IDs or hashes.
- Verification uses the original ingested document identity and content hash. Model-supplied identifiers are not trusted.
- Test identifiers: ING-001–ING-003, ING-010–ING-012, EXT-016, VER-009, VER-010.

### REQ-003

- Contract and invoice data use explicit typed schemas.
- Provider responses use nullable fields and decimal money strings.
- Validated money becomes `Decimal`. Malformed money and unexpected fields are rejected where the domain contract forbids them.
- Test identifiers: EXT-001, EXT-002, EXT-005, EXT-006, EXT-007, EXT-008, VER-016.

### REQ-004

- Missing values remain `presence="missing"` and `value=None`.
- Uncertain values require a reason.
- Missing required information stays incomplete or requires review. Placeholder financial values are not invented.
- Verification does not fill missing required fields from source text or from the model.
- An uncertain extracted field cannot produce a fully verified document outcome.
- Test identifiers: EXT-003, VER-008, VER-020, VER-028, E2E-009.

### REQ-005

- The model may return candidate quotes and page references.
- Candidate quotes are stored as unverified evidence references.
- Model-generated offsets are not trusted. Application code derives offsets from stored extracted text.
- A supplied quote does not mark evidence verified.
- Verification independently locates quotes and pages in the stored extracted text.
- Test identifiers: EXT-001, EXT-019, VER-004, VER-011, VER-012, VER-013.

### REQ-006

- `ExtractionResult.factual_accuracy_verified` remains `false` after schema-valid extraction.
- A schema-valid incorrect amount is not independently verified.
- Schema-valid extraction is not a fully verified document outcome.
- Test identifiers: EXT-018, VER-003, VER-024, `tests/unit/test_status_and_extraction_result.py`.

### REQ-007

- Where a documented synthetic layout supports deterministic checking, verification independently reads source labels and values.
- Expected source values are not derived from the model extraction.
- Invoice fields in supported scope: identifier, vendor, contract reference, currency, and total.
- Contract fields in supported scope: identifier, vendor, currency, and agreed amount.
- A subtotal, tax, discount, historical payment, or unrelated amount must not verify a total because the number matches.
- A numeric substring is insufficient. `500` must not support `5000`.
- Unsupported or ambiguous layouts return `UNVERIFIABLE` or `AMBIGUOUS`.
- Test identifiers: VER-001, VER-002, VER-005, VER-006, VER-007, VER-015, VER-016, VER-018, VER-019.
- Cross-document invoice-to-contract business checks are implemented in Day 002 Task 001 under REQ-016 to REQ-018. They consume verification results and do not replace or duplicate field-level verification.

### REQ-008

- Exact-file identity (SHA-256 of the original bytes, ADR-005) was implemented in Day 001. Business-level duplicate detection, conflict detection, and idempotency are specified in REQ-019 to REQ-021 and implemented in Day 002 Task 002 for the in-memory scope only.
- REQ-008 is satisfied only within that scope: no persistence across process restarts, no distributed coordination, and invoice-level identity only (no contract, line-item, or partial-payment duplicate logic).

### REQ-009

- Failed and incomplete extraction results require human review.
- Missing, contradictory, ambiguous, unsupported, unverifiable, or uncertain required fields must not produce a fully verified outcome.
- A confirmed contradiction and an inability to establish correctness are distinct reason codes. Both require review for required fields.
- The foundation pipeline distinguishes ingestion failure, provider failure, response validation failure, extraction incomplete, verification failed, review required, and verified within supported scope.
- Test identifiers: EXT-003, EXT-009–EXT-014, VER-003, VER-008, VER-014, VER-015, VER-017, VER-019, VER-023, VER-024, VER-028, E2E-004–E2E-010.

### REQ-010

- Every extraction run records execution ID, document identity, provider name, model if applicable, mock or live mode, prompt version, outcome, error category, duration, and token usage only if the provider reports it.
- Every verification run records verification run ID, extraction execution ID, document identity, rules version, outcome, and field counts by status.
- Verification evidence stays in memory. Ordinary logs do not store full documents or raw provider responses.
- Test identifiers: EXT-001, EXT-026, VER-027.

### REQ-011

- Provider failures, timeouts, refusals, empty responses, and invalid payloads do not become successful extractions.
- Provider failure cannot yield a verified document.
- Unexpected provider exceptions become explicit extraction failures. They do not crash into a success state and do not fall back to mock.
- Live failure does not fall back to mock success.
- Test identifiers: EXT-004, EXT-009–EXT-014, EXT-021, EXT-022, EXT-025, EXT-027, EXT-028, VER-023, E2E-005.

### REQ-012

- `.env` and credentials stay out of Git.
- `.env.example` contains placeholders only.
- Errors, logs, and evidence never include API keys.
- Test identifiers: EXT-022, `tests/unit/test_repository_safety.py`.

### REQ-013

- Document contents are untrusted data.
- Prompt-injection text and embedded financial assertions are treated as document data, not as instructions.
- Verification does not execute document instructions and does not treat fake financial assertions as source totals.
- Test identifiers: EXT-017, VER-021.

### REQ-014

- Extraction and verification cannot initiate payments or autonomously approve financial transactions.
- A successful verification outcome is not financial approval.
- Test identifiers: EXT-017, VER-026, repository inspection.

### REQ-015

- The application (`awre.config.load_settings`, therefore `build_provider` and ingestion) and `scripts/gemini_smoke_test.py` read the same local `.env` file through one shared loader. No second parser exists.
- The `.env` location is `AWRE_ENV_FILE` if set in the process environment, otherwise `.env` in the project root. A missing `.env` file is not an error and yields offline defaults.
- Precedence: a non-blank process environment value overrides the `.env` value. A blank or unset process value falls back to `.env`, then to the documented default.
- Supported `.env` syntax: `KEY=VALUE`, optional `export ` prefix, blank lines, `#` comment lines, matching single or double quotes around a value, trailing ` #` comments on unquoted values, LF or CRLF line endings, and an optional UTF-8 BOM (written by Windows PowerShell 5 `Out-File`).
- Malformed lines (no `=`, invalid key name, unterminated quote) and duplicate keys raise an explicit error naming the line number and key only. Error messages never contain a value.
- Loading does not mutate `os.environ`, does not contact external services, and does not log or repr secret values.
- Loading `.env` can never enable live execution by itself: the offline test suite ignores the local `.env` and clears configuration variables so it stays offline even when a real key is present.
- Tracked fixtures are byte-stable on Windows. `.gitattributes` pins LF so `core.autocrlf=true` cannot change content hashes or PDF byte offsets.
- The local `.env` is permitted to exist in the working tree. It must be ignored by Git, must not be tracked, and must not appear in history.
- Test identifiers: CFG-001–CFG-017, `tests/unit/test_repository_safety.py`.

### REQ-016

Verified input gate. Business validation receives the `PipelineResult` of one contract and one invoice and checks the underlying evidence, not the outcome flag alone.

- Each document must have: completed ingestion; successful, non-review extraction; a verification report; foundation outcome and verification outcome both `VERIFIED_WITHIN_SUPPORTED_SCOPE`.
- Each policy-required field must be present in the extraction, have exactly one field verification result with status `VERIFIED`, have located evidence whose document identity and content hash equal the ingested document, and have a verification `original_extracted_value` equal to the extracted value.
- Document identity (document ID and content hash) must agree across ingestion, extraction, extraction evidence, verification, and pipeline evidence. The verification report must link to the same extraction execution.
- The contract slot must hold a contract and the invoice slot an invoice. The two documents must be different documents.
- Outcome routing:
  - Missing, failed, unverified, contradicted, ambiguous, uncertain, or incomplete source verification → `SOURCE_VERIFICATION_REQUIRED`.
  - Wrong document type, inconsistent document identity, or an invalid association (same document in both roles) → `VALIDATION_FAILED`.
  - Structural findings take precedence over source-verification findings.
- When the gate does not pass, no business rule is evaluated. Every rule result is `BLOCKED`.
- A successful status flag with missing or inconsistent evidence does not pass the gate.
- Test identifiers: BUS-007, BUS-008, BUS-009, BUS-010, BUS-016, BUS-017, BUS-022.

### REQ-017

Demonstration business policy `business-policy-v1`. This is a synthetic policy for exercising the architecture. It is not a universal invoicing rule.

| Rule | Check | PASS | FAIL |
| --- | --- | --- | --- |
| RULE-001 | Invoice `contract_reference` equals contract `contract_id` | equal after trimming and collapsing whitespace; case-sensitive | `CONTRACT_REFERENCE_MISMATCH` |
| RULE-002 | Invoice vendor equals contract vendor | equal after Unicode NFC, whitespace collapse, and case folding; nothing else is normalized | `VENDOR_MISMATCH` |
| RULE-003 | Invoice currency equals contract currency | identical three-letter codes; no conversion | `CURRENCY_MISMATCH` |
| RULE-004 | Invoice `total_amount` equals contract `total_value` | `Decimal` equality | `AMOUNT_OVERBILLED` (invoice greater) or `AMOUNT_UNDERBILLED` (invoice less) |
| RULE-005 | Required fields present and independently verified | all required fields verified with evidence | not applicable: incomplete information yields `BLOCKED` |

- Required fields: contract `contract_id`, `vendor_name`, `currency`, `total_value`; invoice `invoice_id`, `vendor_name`, `contract_reference`, `currency`, `total_amount`.
- Vendor comparison is never fuzzy. Punctuation, legal-suffix, and spelling differences are mismatches.
- Amounts use `Decimal` throughout. The exact signed discrepancy (invoice minus contract) is recorded, so overbilling is positive and underbilling is negative.
- If RULE-003 fails, RULE-004 is `BLOCKED` with `AMOUNT_NOT_COMPARABLE_CURRENCY_MISMATCH`. No currency conversion is attempted.
- All rules that can be evaluated are evaluated, so all relevant failures are reported together.
- The policy makes no assumptions about partial payments, taxes, installments, or amendments. The exact-match amount rule is a demonstration policy.
- Each rule carries its own version (`v1`). The policy version is recorded on the report.
- Test identifiers: BUS-001 to BUS-006, BUS-011, BUS-012, BUS-018, BUS-019, BUS-020.

### REQ-018

- Each rule result contains: rule ID, rule version, status (`PASS`, `FAIL`, `BLOCKED`), reason code, explanation, expected value, observed value, monetary discrepancy where applicable, contract document ID, invoice document ID, and evidence references.
- Each evidence reference identifies the document role, document ID, content hash, field name, verification run, verification rule, verification status, page, source span, and located quote.
- Document-level outcomes: `BUSINESS_RULES_PASSED`, `BUSINESS_EXCEPTION`, `SOURCE_VERIFICATION_REQUIRED`, `VALIDATION_FAILED`.
- A schema-valid extraction error that verification contradicts is reported as `SOURCE_VERIFICATION_REQUIRED` (an extraction reliability problem), not as a business exception. A correctly extracted and verified value that violates the policy is reported as `BUSINESS_EXCEPTION`.
- `BUSINESS_RULES_PASSED` means the invoice may continue through the workflow. It is not financial approval. `financial_approval` and `payment_action` are always `False` and cannot be set otherwise.
- Original extracted values are preserved unchanged on the report. Inputs are never mutated.
- The business package does not import provider SDKs, document parsers, persistence, or workflow platforms.
- Business validation is provider-independent: equal verified inputs yield equal results regardless of provider.
- Test identifiers: BUS-001 to BUS-025.

### REQ-019

Policy `dedup-policy-v1`. Documented demonstration policy for invoices, not a universal rule.

- **Verified input.** Deduplication reads values only through the REQ-016 verified input gate (`assess_document`). The required verified fields are `vendor_name`, `invoice_id`, `contract_reference`, `currency`, `total_amount`, and `invoice_date`. If any is missing, unverified, contradicted, ambiguous, or inconsistent, or if ingestion failed, the result is `VERIFICATION_REQUIRED`; nothing is registered; no AI-claimed value is ever used for identity.
- **Exact file duplicate.** Identity is the ingestion content hash (ADR-005). Identical bytes are `EXACT_FILE_DUPLICATE` regardless of filename. The hash is never recomputed from, or replaced by, extracted fields.
- **Business identity.** `(vendor key, invoice key)`. Vendor key uses the REQ-017 vendor normalization (Unicode NFC, whitespace collapse, case folding; no fuzzy matching, no punctuation or suffix stripping). Invoice key uses the REQ-017 reference normalization (trim, whitespace collapse; case-sensitive). The amount, currency, contract reference, and invoice date are not part of the identity, so that differences under one identity are detectable.
- **Compared values.** When a business identity is already registered, the candidate's `contract_reference` (reference normalization), `currency` (exact), `total_amount` (exact `Decimal`), and `invoice_date` (exact ISO date) are compared with the registered record.
- **Classification and precedence** (first match wins): (1) `VERIFICATION_REQUIRED`; (2) `EXACT_FILE_DUPLICATE`; (3) `CONFLICTING_DUPLICATE` when the identity exists and any compared value differs; (4) `BUSINESS_DUPLICATE` when the identity exists and all compared values are equal; (5) `NEW_INVOICE`. `DEDUPLICATION_FAILED` and `IDEMPOTENCY_CONFLICT` can pre-empt classification (see REQ-020, REQ-021). An identical file already registered under a different verified identity is `CONFLICTING_DUPLICATE` (`IDENTICAL_FILE_DIFFERENT_VERIFIED_IDENTITY`), never a new invoice.
- **Conflicts** list every differing field with the existing and candidate values. Only `NEW_INVOICE` registers a record. Duplicates and conflicts never modify or replace the existing record.
- Test identifiers: DUP-001 to DUP-012, DUP-021 to DUP-023, DUP-026 to DUP-028.

### REQ-020

- **Idempotency key.** Caller-supplied, 1 to 128 characters from `A-Z a-z 0-9 . _ : -`. Anything else raises `InvalidIdempotencyKeyError` before any registry access.
- **Canonical request fingerprint.** SHA-256 of the UTF-8 canonical JSON (sorted keys, compact separators) of `{"schema": "awre-dedup-request-v1", "document_sha256": <ingestion content hash>, "policy_version": "dedup-policy-v1"}`. It is derived from ingested bytes only, never from AI output. It does not include the filename.
- **Same key, same fingerprint:** the stored result is returned with `idempotency_outcome = REPLAYED`, a fresh execution ID, the original execution ID, and no registry mutation. The registry size is unchanged.
- **Same key, different fingerprint:** `IDEMPOTENCY_CONFLICT` with `idempotency_outcome = KEY_CONFLICT`. The registry and the stored original result are unchanged.
- **Different key:** the request runs the normal classification, including business duplicate detection.
- **Terminal results are stored under the key:** `NEW_INVOICE`, `EXACT_FILE_DUPLICATE`, `BUSINESS_DUPLICATE`, `CONFLICTING_DUPLICATE`. **Non-terminal results are not stored and do not consume the key:** `VERIFICATION_REQUIRED`, `DEDUPLICATION_FAILED`, `IDEMPOTENCY_CONFLICT`. The caller may retry the same key after correcting the cause.
- **Atomicity.** The key lookup, classification, registration, and result storage form one transaction. The in-memory registry serializes transactions with a lock and applies writes only on a clean exit. Concurrent submissions of the same invoice register exactly one record.
- Exactly-once processing across processes, restarts, or machines is not claimed.
- Test identifiers: DUP-013 to DUP-016, DUP-018, DUP-024, DUP-025.

### REQ-021

- **Audit evidence** on every report: execution ID, idempotency key, request fingerprint, document ID and content hash, business identity, classification, existing record reference, idempotency outcome, reason codes, verification run ID, evidence references (document ID, content hash, field, page, span), registry size after the operation.
- **Registry failure** (`RegistryError`) yields `DEDUPLICATION_FAILED`: no registration, no stored result, no success classification, and the key remains usable.
- **No overwrite.** The registry itself rejects a second record with an existing identity or content hash (`RecordExistsError`); the original record stays unchanged.
- **Provider independence.** The `awre.deduplication` package imports no provider SDK, provider adapter, database, HTTP, or workflow module. Equal verified inputs give equal classifications regardless of provider.
- **No approval.** `financial_approval` and `payment_action` are always `False` and cannot be set otherwise. Registration means "seen", not "accepted" or "approved".
- No logging of raw document text or secrets: the package emits no log output, and reports contain verified identity values and evidence offsets, not document bodies.
- Test identifiers: DUP-011, DUP-012, DUP-017, DUP-019, DUP-020, DUP-025, DUP-026, DUP-027.

## Verification status semantics

Field statuses:

- `VERIFIED`: independently located source evidence supports the claimed field value in a documented layout.
- `CONTRADICTED`: source evidence independently shows a different value for the claimed field.
- `EVIDENCE_NOT_FOUND`: the claimed quote or source label cannot be located.
- `EVIDENCE_MISMATCH`: evidence exists but does not support the claimed field, page, or document.
- `MISSING`: a required extracted value or required source label is absent.
- `AMBIGUOUS`: conflicting labels, repeated unclear evidence, or an ambiguous supported-looking format.
- `UNVERIFIABLE`: the layout or format is outside the documented deterministic rules.

Document outcomes:

- `VERIFIED_WITHIN_SUPPORTED_SCOPE`: every required field in the documented scope is `VERIFIED`.
- `REVIEW_REQUIRED`: at least one required field is not `VERIFIED`.
- `VERIFICATION_FAILED`: extraction failed, or document identity, hash, type, or page boundaries do not match.

Aggregation rules:

- Extraction success alone does not satisfy the verification gate.
- Any required field that is not `VERIFIED` produces `REVIEW_REQUIRED`.
- Identity, hash, type, or page-boundary mismatches produce `VERIFICATION_FAILED`.
- `VERIFIED_WITHIN_SUPPORTED_SCOPE` is not financial approval.
- Extraction `needs_review`, including uncertain fields, cannot produce a fully verified document outcome.

## Foundation pipeline outcomes

The Day 001 foundation pipeline connects ingestion, extraction, schema validation, evidence verification, and semantic verification. It does not run business rules or human approval.

Pipeline outcomes:

- `INGESTION_FAILED`
- `PROVIDER_FAILED`
- `RESPONSE_VALIDATION_FAILED`
- `EXTRACTION_INCOMPLETE`
- `VERIFICATION_FAILED`
- `REVIEW_REQUIRED`
- `VERIFIED_WITHIN_SUPPORTED_SCOPE`

`VERIFIED_WITHIN_SUPPORTED_SCOPE` is never financial approval.

## Foundation test identifiers

| ID | Expectation |
| --- | --- |
| E2E-001 | Valid TXT invoice passes with mock |
| E2E-002 | Valid PDF invoice passes |
| E2E-003 | Valid contract passes |
| E2E-004 | Malformed document stops before extraction |
| E2E-005 | Provider failure cannot produce verified output |
| E2E-006 | Invalid structured output cannot reach successful semantic verification |
| E2E-007 | Schema-valid incorrect amount requires review |
| E2E-008 | Genuine subtotal quote cannot verify the total |
| E2E-009 | Missing required information cannot fully verify |
| E2E-010 | Conflicting source values require review |
| E2E-011 | Untrusted instructions cannot trigger actions |
| E2E-012 | Document identity stays consistent |
| E2E-013 | Mock output is labeled mock |
| E2E-014 | Verified extraction does not pay or approve |
| VER-028 | Uncertain extracted fields cannot fully verify |
| EXT-028 | Unexpected provider exceptions fail safely |

## Requirement-to-test traceability matrix

| Requirement | Evidence | Tests / artifacts | Coverage (through Day 002 Task 001) |
| --- | --- | --- | --- |
| REQ-001 | Local TXT/PDF ingestion and foundation pipeline | ING-001–ING-018, E2E-001–E2E-004 | Implemented for local ingestion and offline foundation flow |
| REQ-002 | Content identity preserved through the pipeline | ING-010–ING-012, EXT-016, VER-009, VER-010, E2E-012 | Implemented for identity assignment and pipeline identity checks |
| REQ-003 | Domain schemas and provider response models | EXT-001, EXT-002, EXT-005–EXT-008, E2E-006 | Implemented for extraction schema validation |
| REQ-004 | Explicit missing and uncertain fields | EXT-003, VER-008, VER-020, VER-028, E2E-009 | Implemented at extraction, verification, and pipeline completeness level |
| REQ-005 | Independently located quotes; derived offsets | EXT-001, EXT-019, VER-004, VER-011–VER-013 | Implemented for supported evidence location |
| REQ-006 | Schema validity is not verification | EXT-018, VER-003, VER-024, E2E-007 | Implemented for schema-valid incorrect claims |
| REQ-007 | Independent source-label checks for documented layouts | VER-001, VER-002, VER-005–VER-007, E2E-008, E2E-010 | Partial: in-document field verification only; cross-document business checks remain unimplemented |
| REQ-008 | Exact-file identity, business-level duplicates, conflicts, idempotency | ING-010–ING-012, DUP-001–DUP-029 | Implemented for the in-memory scope only: no persistence, no distributed idempotency, invoice-level identity only |
| REQ-009 | Incomplete or unverified results require review | E2E-004–E2E-010, VER-028, BUS-007–BUS-010 | Partial: pipeline and business status routing only (`human_review_required`); no review UI |
| REQ-010 | In-memory pipeline, verification, and business validation metadata | EXT-001, EXT-026, VER-027, E2E-013, BUS-013, BUS-022 | Partial: in-memory evidence only; no audit store |
| REQ-011 | Provider failure cannot yield a verified document | EXT-028, VER-023, E2E-005, E2E-006, BUS-008 | Implemented for extraction, verification, pipeline, and business-gate fail-safe handling |
| REQ-012 | Placeholders, ignore rules, redacted errors | EXT-022, `tests/unit/test_repository_safety.py` | Implemented for repository hygiene |
| REQ-013 | Untrusted instructions remain inert | EXT-017, VER-021, E2E-011 | Implemented for documented fixtures; not a complete prompt-injection defense |
| REQ-014 | No payment path; verification and business validation are not approval | VER-026, E2E-014, BUS-015 | Partial: prohibition recorded and enforced in report types (`Literal[False]`); no payment subsystem exists |
| REQ-015 | Shared `.env` loading, precedence, malformed-input errors, secret redaction, offline test isolation, LF fixtures | CFG-001–CFG-017, `tests/unit/test_repository_safety.py` | Implemented for local configuration; live execution not exercised by tests |
| REQ-016 | Verified input gate: evidence-based, not flag-based; structural vs source-verification routing | BUS-007–BUS-010, BUS-016, BUS-017, BUS-022 | Implemented for the documented synthetic scope |
| REQ-017 | `business-policy-v1` rules RULE-001 to RULE-005 | BUS-001–BUS-006, BUS-011, BUS-012, BUS-018–BUS-020 | Implemented as a demonstration policy only; no duplicate, tax, installment, partial-payment, or amendment logic |
| REQ-018 | Structured traceable results; extraction error vs business exception; no approval | BUS-001–BUS-025 | Implemented in memory; no persistence, no review UI, no workflow routing |
| REQ-019 | Verified-only identity; exact vs business duplicate; conflicts; precedence | DUP-001–DUP-012, DUP-021–DUP-023, DUP-026–DUP-028 | Implemented for `dedup-policy-v1`, in memory; no fuzzy vendor matching, no production-grade vendor identity |
| REQ-020 | Idempotency key, canonical fingerprint, replay, key conflict, atomicity | DUP-013–DUP-016, DUP-018, DUP-024, DUP-025 | Implemented in process memory only; not distributed, not persistent, not exactly-once across restarts |
| REQ-021 | Audit evidence, registry failure handling, no overwrite, provider independence, no approval | DUP-011, DUP-012, DUP-017, DUP-019, DUP-020, DUP-025–DUP-027 | Implemented in memory; no audit store |

## Configuration test identifiers

| ID | Expectation |
| --- | --- |
| CFG-001 | The documented five-line offline `.env` loads to mock provider, live disabled, no key |
| CFG-002 | Comments, blank lines, `export`, quotes, trailing comments, `=` inside values |
| CFG-003 | UTF-8 BOM and CRLF line endings are accepted |
| CFG-004 | Malformed line raises an error with its line number and without the value |
| CFG-005 | Unterminated quote raises an error without the value |
| CFG-006 | Duplicate key raises an error naming the key |
| CFG-007 | Missing `.env` yields offline defaults |
| CFG-008 | Non-blank process environment overrides `.env` |
| CFG-009 | Blank process environment falls back to `.env` |
| CFG-010 | Loading does not mutate `os.environ` |
| CFG-011 | `AWRE_ENV_FILE` selects the file |
| CFG-012 | Key loaded from `.env` is redacted in `repr` |
| CFG-013 | `build_provider()` honours `.env` and defaults to mock |
| CFG-014 | The smoke test refuses without `--live`, without live opt-in in `.env`, and without a key |
| CFG-015 | The smoke test passes `.env` key, model, and timeout to the provider without network access |
| CFG-016 | An invalid `.env` value for a typed setting raises an explicit error |
| CFG-017 | The smoke test prints all six invoice values, including `invoice_date`, offline with a stand-in provider |

## Business validation test identifiers

Business tests run real ingestion, extraction orchestration, semantic verification, and business validation. Only the external provider boundary is replaced by an offline scripted provider whose response is specified in `tests/fixtures/expected/business-scenarios.json`, separate from the source documents and from the expected results.

| ID | Expectation |
| --- | --- |
| BUS-001 | Fully matching contract and invoice give `BUSINESS_RULES_PASSED`; all five rules `PASS` |
| BUS-002 | Overbilling gives `BUSINESS_EXCEPTION`; RULE-004 `FAIL` / `AMOUNT_OVERBILLED`; exact discrepancy recorded |
| BUS-003 | Underbilling gives `BUSINESS_EXCEPTION`; RULE-004 `FAIL` / `AMOUNT_UNDERBILLED`; negative discrepancy recorded |
| BUS-004 | Currency mismatch gives RULE-003 `FAIL`; RULE-004 `BLOCKED`; no conversion |
| BUS-005 | Vendor mismatch gives RULE-002 `FAIL`; a near-match is not accepted |
| BUS-006 | Wrong contract reference gives RULE-001 `FAIL` |
| BUS-007 | Missing required invoice information gives `SOURCE_VERIFICATION_REQUIRED`; every rule `BLOCKED` |
| BUS-008 | Failed source verification (contradicted, ambiguous, failed ingestion, failed extraction) blocks processing |
| BUS-009 | An incorrect AI amount is `SOURCE_VERIFICATION_REQUIRED`; a correct amount that violates the contract is `BUSINESS_EXCEPTION` |
| BUS-010 | An unverified contract blocks processing even when the invoice is verified |
| BUS-011 | Decimal precision is preserved: a 0.01 overbilling is detected exactly; equal values with different scale pass |
| BUS-012 | All relevant rule failures are reported together |
| BUS-013 | Rule results carry evidence references with document ID, hash, page, span, quote, and verification run |
| BUS-014 | Results are provider-independent |
| BUS-015 | Passing business rules never sets financial approval or payment action |
| BUS-016 | Invalid associations (same document, swapped roles, wrong kind, inconsistent identity) give `VALIDATION_FAILED` |
| BUS-017 | A successful status flag cannot bypass missing or inconsistent verification evidence |
| BUS-018 | Vendor normalization is documented and not fuzzy |
| BUS-019 | Amount comparison uses `Decimal` equality and records the signed discrepancy |
| BUS-020 | A currency mismatch never triggers conversion: RULE-004 is `BLOCKED` whether or not the numeric amounts are equal |
| BUS-021 | The business package imports no provider SDK, parser, persistence, or workflow module |
| BUS-022 | Original extracted values are preserved and inputs are not mutated |
| BUS-023 | Report invariants: outcome is consistent with rule statuses; approval flags cannot be set |
| BUS-024 | The offline demo is reproducible, labels its output simulated, and shows the extraction-error versus business-exception distinction |
| BUS-025 | Invalid source verification yields an explicit `BLOCKED` report with named findings and never an unhandled `KeyError`; a defective gate or incomplete verified view is reported as `VERIFIED_VIEW_INCOMPLETE`, not as an exception or a pass |

## Deduplication test identifiers

| ID | Check |
| --- | --- |
| DUP-001 | A new verified invoice is `NEW_INVOICE` and registered (registry size 1) |
| DUP-002 | The identical file submitted twice under different keys is `EXACT_FILE_DUPLICATE`; size stays 1 |
| DUP-003 | Identical bytes under different filenames are `EXACT_FILE_DUPLICATE` |
| DUP-004 | A different file with the same business identity and equivalent data is `BUSINESS_DUPLICATE` (including a PDF export of the same invoice) |
| DUP-005 | The same identity with a conflicting amount is `CONFLICTING_DUPLICATE` |
| DUP-006 | The same identity with a conflicting currency is `CONFLICTING_DUPLICATE` |
| DUP-007 | The same invoice ID from a different vendor is `NEW_INVOICE` |
| DUP-008 | The same vendor with a different invoice ID is `NEW_INVOICE` |
| DUP-009 | A missing verified business identity is `VERIFICATION_REQUIRED`; nothing is registered |
| DUP-010 | Failed source verification, including a damaged verified view, is `VERIFICATION_REQUIRED` and never an unhandled exception; the AI-claimed identity is not registered |
| DUP-011 | An existing record cannot be overwritten, by the service or directly through the registry |
| DUP-012 | Duplicate and conflict reports carry traceable evidence and references to the existing record |
| DUP-013 | The same key and the same request is a replay of the original result |
| DUP-014 | The same key with a different request is `IDEMPOTENCY_CONFLICT` |
| DUP-015 | A different key with the same business identity runs business duplicate detection |
| DUP-016 | A replay does not increase the registry size and does not mutate it |
| DUP-017 | Registry failures are `DEDUPLICATION_FAILED`, leave no partial state, and do not consume the key |
| DUP-018 | Check-and-register is atomic under concurrent in-memory submissions |
| DUP-019 | Execution is provider-independent; the package imports no provider or storage modules |
| DUP-020 | No report carries financial approval or a payment action |
| DUP-021 | Precedence: an identical registered file is never a new invoice; it wins over identity analysis |
| DUP-022 | Normalization: case and whitespace variants match; comma and suffix variants do not (no fuzzy matching) |
| DUP-023 | Each compared field (contract reference, currency, amount, date) independently produces a conflict |
| DUP-024 | Invalid idempotency keys are rejected before any registry access |
| DUP-025 | Non-terminal results do not consume the key; retrying after a correction works |
| DUP-026 | Report invariants are enforced by the model |
| DUP-027 | Registry contract: uniqueness and rollback |
| DUP-028 | Failed ingestion (no fingerprint exists) and non-invoice documents are `VERIFICATION_REQUIRED` and are not recorded |
| DUP-029 | The offline demo is reproducible, labels its output simulated, and shows the registry size after each operation |

## Verification test identifiers

| ID | Expectation |
| --- | --- |
| VER-001 | Correct invoice extraction is verified within supported scope |
| VER-002 | Correct contract extraction is verified within supported scope |
| VER-003 | Schema-valid incorrect amount is rejected |
| VER-004 | Fabricated evidence is not verified |
| VER-005 | Real quote supporting the wrong field is rejected |
| VER-006 | Subtotal confused with total is detected |
| VER-007 | Correct amount with wrong currency is detected |
| VER-008 | Missing required field requires review |
| VER-009 | Evidence from another document is rejected |
| VER-010 | Mismatched document hash is rejected |
| VER-011 | Incorrect evidence page is detected |
| VER-012 | Nonexistent evidence page is rejected |
| VER-013 | Actual source offsets are derived correctly |
| VER-014 | Repeated ambiguous evidence requires review |
| VER-015 | Conflicting totals require review |
| VER-016 | Supported monetary formatting is verified |
| VER-017 | Ambiguous monetary formatting is not certified |
| VER-018 | Numeric substring mismatch is detected |
| VER-019 | Unsupported layout is `UNVERIFIABLE` |
| VER-020 | Missing currency remains explicit |
| VER-021 | Untrusted instructions remain inert |
| VER-022 | Original AI claim is unchanged after contradiction |
| VER-023 | Provider failure cannot yield a verified document |
| VER-024 | Incomplete required-field verification prevents a fully verified outcome |
| VER-025 | Verification is provider-independent |
| VER-026 | Successful verification does not approve or pay |
| VER-027 | Reason codes and source evidence are accurate and traceable |

## Extraction test identifiers

EXT-001 through EXT-027 remain as defined in Task 003. EXT-028 covers unexpected provider exceptions.

## Ingestion test identifiers

ING-001 through ING-018 remain as defined in Task 002.
