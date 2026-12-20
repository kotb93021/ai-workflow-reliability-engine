# AWRE requirements

Status: Day 002 Task 003.

These requirements govern implementation. A requirement listed here is not evidence that the corresponding runtime capability already exists; the traceability table states the coverage actually implemented. Day 002 Task 003 adds workflow orchestration and exception routing (REQ-022 to REQ-025, WF-001 to WF-040). Day 003 Task 001 adds durable SQLite persistence and atomic workflow finalization (REQ-026 to REQ-037, PER-001 to PER-041). None of this claims human approval, an API, n8n, a dashboard, payment handling, production readiness, or live Gemini verification of the workflow.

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
- **REQ-022.** a deterministic workflow shall connect the existing foundation pipeline, business validation, and deduplication for one contract and one invoice through explicit states and a documented transition table, reject invalid transitions, never mark a stage that did not execute as completed, and never approve or pay.
- **REQ-023.** a centralized, versioned routing policy shall map every combination of component outcomes to exactly one terminal routing outcome by a documented precedence, shall fail closed on any unexpected, missing, or unsupported component outcome, and shall classify every exception into a structured category with an explicit retry disposition.
- **REQ-024.** the workflow shall be idempotent under a workflow idempotency key and a canonical workflow request fingerprint that covers both documents' content identities and the business, deduplication, and workflow policy versions; a replay shall create no second invoice record and no second review item, and key reuse with any different request component shall be an explicit conflict.
- **REQ-025.** every workflow execution shall produce ordered, in-memory execution evidence of actual events only, linked to the existing extraction, verification, business, and deduplication evidence, and shall create a review item (a recommendation, never an approval) for the routing outcomes that need a person.
- **REQ-026.** registered invoice identities shall be persisted in a SQLite database, survive closing and reopening the database and a separate-process restart, be immutable, preserve exact `Decimal` values, and have uniqueness of business identity and of content hash enforced by database constraints.
- **REQ-027.** invoice-level deduplication results shall be persisted under the invoice-level idempotency key, validated when loaded, and replayed after a reopen with the semantics of the in-memory registry.
- **REQ-028.** workflow idempotency shall be durable: a stored terminal result shall be replayed after a reopen without any provider call, a key reused with a different invoice, contract, or policy version shall be an explicit conflict, invoice-level and workflow-level keys shall remain separate namespaces, and keys shall be retained indefinitely (no automatic expiry).
- **REQ-029.** terminal workflow executions and their ordered events shall be persisted with all policy versions, document identities, references, reason codes, retry eligibility, and approval and payment flags, and shall round-trip without loss.
- **REQ-030.** review items shall be persisted with unique identity, exactly one per stored execution that needs a person, linked by foreign key to their execution, and never duplicated by a replay or a retry.
- **REQ-031.** workflow finalization with the SQLite stores shall be atomic: invoice registration, the deduplication result, the workflow terminal result, its events, and the review item shall be committed in one SQLite transaction or all rolled back; the workflow idempotency key and the duplicate identity shall be rechecked inside that transaction; no provider or network call shall occur inside it.
- **REQ-032.** failures at defined points inside the finalization transaction shall roll back all applicable changes and shall be reported as retryable failures; a failure after a successful commit shall be reported as an uncertain commit outcome and a retry shall discover the committed result without duplicating any record; rolled back, committed, and uncertain outcomes shall be distinguished.
- **REQ-033.** after a restart (database reopened with newly constructed services, and a separate operating-system process), previously committed results shall be replayed or classified by the same policy, and rolled back work shall be absent.
- **REQ-034.** database integrity shall be enforced and verified independently: foreign keys enabled on every connection, unique and check constraints, parameterized SQL only, `PRAGMA integrity_check` and `foreign_key_check` clean, and malformed or inconsistent stored data shall be rejected explicitly when loaded rather than coerced.
- **REQ-035.** concurrent submissions through separate connections shall produce no duplicate invoice record, no second terminal result under one key, no duplicate review item, no partial state, and the documented conflict classifications; lock contention shall be bounded and explicit.
- **REQ-036.** the database shall carry an explicit schema version in a migrations table with checksums; initialization shall be deterministic and repeatable, shall reject an unsupported newer schema and a tampered migration record, and shall never delete or recreate existing data on failure.
- **REQ-037.** database failures shall map to explicit domain or operational failure results and never to a success; the in-memory implementations and their behavior shall remain available and unchanged; the database shall not store source documents or raw provider responses; no approval or payment action shall exist; database files shall not be tracked by Git.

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

### REQ-022

- **Entry point.** `WorkflowService.run(contract_path, invoice_path, idempotency_key)` returns a `WorkflowResult`. It consumes the existing `FoundationPipeline`, `BusinessValidationService`, and `DeduplicationService` through narrow protocols and re-implements none of their logic.
- **States (ordered).** `RECEIVED`, `INGESTION_COMPLETED`, `EXTRACTION_COMPLETED`, `SOURCE_VERIFICATION_COMPLETED`, `BUSINESS_VALIDATION_COMPLETED`, `DEDUPLICATION_COMPLETED`, `ROUTED`. A state means that stage executed to completion (a stage that completed with an exception still advances). A stage that failed or was blocked does not advance.
- **Transition table.** Each state may move to the next state in the order above, or directly to `ROUTED`. `ROUTED` is terminal. Every other transition raises `InvalidTransitionError`.
- **Stage statuses.** `COMPLETED`, `COMPLETED_WITH_EXCEPTION`, `FAILED`, `BLOCKED`, `SKIPPED`, `REPLAYED`. `SKIPPED` means the stage was not invoked because an earlier outcome made it inapplicable. `BLOCKED` means the stage was invoked and could not evaluate its input. A `SKIPPED` or `BLOCKED` stage is never reported as `COMPLETED`. Contract and invoice have separate stage results.
- **No second implementation.** The workflow does not parse documents, call a provider directly, verify fields, evaluate business rules, or classify duplicates itself.
- **Independence.** The `awre.workflows` package imports no provider SDK, provider adapter, web framework, database, or n8n module, and does not import `awre.extraction` or `awre.pipeline.service`.
- Test identifiers: WF-001, WF-028, WF-029, WF-034, WF-035.

### REQ-023

Policy `workflow-policy-v1`. The first matching rule wins.

| Order | Condition | Routing outcome |
| --- | --- | --- |
| 0 | Invalid idempotency key | raises `InvalidIdempotencyKeyError` before any side effect |
| 1 | Unexpected exception from a component | `PROCESSING_FAILED` (type name only is recorded) |
| 2 | Either document fails ingestion | `PROCESSING_FAILED` (`INVALID_OR_UNSUPPORTED_DOCUMENT`) |
| 3 | Stored workflow result for the key | same fingerprint: `IDEMPOTENT_REPLAY`; different: `IDEMPOTENCY_CONFLICT` |
| 4 | Either document fails extraction at the provider | `RETRYABLE_FAILURE` if every failure is retryable, else `PROCESSING_FAILED` |
| 5 | Business gate reports structural failure | `PROCESSING_FAILED` (`INVALID_OR_UNSUPPORTED_DOCUMENT`) |
| 6 | Business gate reports source verification required | `SOURCE_VERIFICATION_REQUIRED`; duplicate detection is not run |
| 7 | Business outcome unknown, or deduplication missing or unknown | `PROCESSING_FAILED` (fail closed) |
| 8 | Deduplication registry failure | `RETRYABLE_FAILURE` |
| 9 | Deduplication requires verification | `SOURCE_VERIFICATION_REQUIRED` |
| 10 | Deduplication key conflict | `IDEMPOTENCY_CONFLICT` |
| 11 | Conflicting duplicate | `DUPLICATE_CONFLICT` (business findings preserved) |
| 12 | Exact-file or business duplicate | `DUPLICATE_BLOCKED` (no second record, no second review item) |
| 13 | New invoice, business exception | `BUSINESS_EXCEPTION` (the verified invoice is registered as seen; registration is not acceptance) |
| 14 | New invoice, business rules passed | `READY_FOR_HUMAN_REVIEW` |

- Duplicate detection runs only when the business gate reports `BUSINESS_RULES_PASSED` or `BUSINESS_EXCEPTION`, that is, only when both documents satisfy the source-verification and structural gates.
- **Exception categories:** invalid or unsupported document, provider authentication failure, provider configuration failure, provider timeout, provider rate limit, provider service unavailable, invalid provider response, unsupported or contradicted extraction, missing information, ambiguous evidence, business rule violation, duplicate invoice, conflicting duplicate, idempotency conflict, registry or internal processing failure.
- **Retry disposition (documented, not automatic).** Retryable: provider timeout, rate limit, service unavailable, and registry or ledger failures. Not retryable: authentication, configuration, invalid or unsupported document, invalid provider response, every document-level review category, and unexpected internal failures. `retry_eligible` is true only for `RETRYABLE_FAILURE`. No automatic retry is performed.
- Error messages and results carry categories and type names only, never provider messages, secrets, or raw responses.
- Registering a verified invoice that has a genuine business discrepancy is a demonstration policy. Business correctness and duplicate classification are separate, independently preserved evidence.
- Test identifiers: WF-001 to WF-020, WF-026, WF-030, WF-033.

### REQ-024

- **Workflow key** is validated with the same rules as the invoice-level key.
- **Workflow request fingerprint.** SHA-256 of canonical JSON (sorted keys, compact separators, ASCII) of `{"schema": "awre-workflow-request-v1", "contract_sha256", "invoice_sha256", "business_policy_version", "dedup_policy_version", "workflow_policy_version"}`. It uses ingested content hashes only, never AI output, filenames, or paths. The roles are separate keys, so swapping contract and invoice changes the fingerprint.
- **Same key, same fingerprint.** The stored terminal result is returned as `IDEMPOTENT_REPLAY` with a new execution ID, the original execution ID, and the original routing outcome. No provider call, no registry change, no new review item.
- **Same key, different invoice, contract, or any policy version.** `IDEMPOTENCY_CONFLICT`, detected before any provider call. The stored original is unchanged.
- **Terminal results stored under the key:** `READY_FOR_HUMAN_REVIEW`, `SOURCE_VERIFICATION_REQUIRED`, `BUSINESS_EXCEPTION`, `DUPLICATE_BLOCKED`, `DUPLICATE_CONFLICT`. **Not stored (the key stays usable):** `RETRYABLE_FAILURE`, `PROCESSING_FAILED`, `IDEMPOTENCY_CONFLICT`, `IDEMPOTENT_REPLAY`.
- **Separate from invoice-level idempotency.** The workflow derives a deterministic invoice-level key (`wf-` plus the SHA-256 of the workflow key) for `DeduplicationService`. Invoice-level duplicate detection (different keys, same invoice) is unchanged and independent.
- **Recovery.** If processing fails after the invoice was registered but before the workflow result was stored, a retry with the same key re-runs the pipelines (provider calls may occur again), reaches the same deduplication result by replay, creates no second invoice record, and creates the review item exactly once.
- **Atomicity.** The ledger stores the terminal result and its review item in one lock-protected operation, first writer wins. The ledger and the invoice registry are separate stores; there is no atomic transaction across them. Not distributed, not persistent, not exactly-once across processes or restarts.
- Test identifiers: WF-021 to WF-025, WF-027, WF-036, WF-038, WF-039.

### REQ-025

- **Events** carry sequence number, workflow execution ID, stage, subject (contract, invoice, or none), previous and next state, outcome, reason codes, related execution reference, and elapsed milliseconds. Only executed stages emit events. Sequence numbers are consecutive from 1, and the last event is the routing event with next state `ROUTED`.
- **Result** carries workflow execution ID, policy versions, request fingerprint, idempotency outcome, both document identities, pipeline, extraction, verification, business, and deduplication references, stage results, events, final state, routing outcome, reason codes, exception, retry eligibility, duration, review item reference, and the preserved business and deduplication reports. Model validation rejects inconsistent combinations, such as `READY_FOR_HUMAN_REVIEW` without a passed business report and a `NEW_INVOICE` classification.
- **Review items** are created only for `READY_FOR_HUMAN_REVIEW`, `SOURCE_VERIFICATION_REQUIRED`, `BUSINESS_EXCEPTION`, and `DUPLICATE_CONFLICT`. Each carries the reason, document references, verification evidence, business findings, and duplicate conflict findings. A review item is a recommendation: `financial_approval` and `payment_action` are `False`.
- No full documents, secrets, or invented confidence scores are recorded. Evidence stays in memory.
- Test identifiers: WF-020, WF-025, WF-031, WF-032, WF-035, WF-040.

### Persistence acceptance criteria (REQ-026 to REQ-037)

- **Engine.** Python standard `sqlite3` only. No new dependency. Connections use `isolation_level=None` (explicit transaction control), `PRAGMA foreign_keys=ON` on every connection, a bounded `busy_timeout`, and WAL journaling for file databases. Writes use `BEGIN IMMEDIATE`. There is no unbounded retry loop: lock contention beyond the busy timeout is an explicit `DatabaseBusyError`.
- **Tables.** `schema_migrations`, `invoice_records`, `deduplication_executions`, `workflow_executions`, `workflow_events`, `review_items`. Constraints: `invoice_records.identity_digest` unique, `invoice_records.content_sha256` unique, `deduplication_executions.idempotency_key` unique, `workflow_executions.idempotency_key` unique, `review_items.review_item_id` primary key, `review_items.workflow_execution_id` unique, `workflow_events (workflow_execution_id, sequence)` primary key. Foreign keys: `workflow_events` and `review_items` reference `workflow_executions`; `workflow_executions` references `deduplication_executions`; `deduplication_executions` references `invoice_records` (registered and existing record); `invoice_records.registered_by_execution_id` references `deduplication_executions` as a deferred foreign key checked at commit.
- **Money.** `total_amount` is stored as exact decimal text. Binary floating point is never used. JSON columns carry `Decimal` as a string. Only canonical plain-digit text (`1250.00`) is written or accepted: exponent notation, `NaN` and non-canonical forms are refused on write and rejected on load, not coerced. A `CHECK (typeof(total_amount) = 'text')` also exists, but SQLite's TEXT affinity converts a bound float to text before the check runs, so the check guards only against `NULL` and `BLOB`. The real protection against floats is that the serializer binds only `str(Decimal)` (PER-008).
- **Serialization.** Pydantic JSON of the existing strict frozen models; loading re-validates with the same models and cross-checks every denormalized column against the JSON. A mismatch, a malformed JSON value, or an event sequence with a gap is `StoredDataError`.
- **Not stored.** Full source documents and raw provider responses. Evidence quotes referenced by review items are stored under the synthetic-data policy. This is not a privacy-safe production document store.
- **Stored workflow results.** Only the five stored terminal outcomes of REQ-024 are persisted. Failures, conflicts and replays are returned and not stored, exactly as in memory.
- **Atomic finalization.** A storage-neutral `FinalizationBoundary` is optional on `WorkflowService`. With it, after provider calls and business validation, one write transaction wraps the in-transaction recheck of the workflow key, duplicate classification with registration, routing, and the ledger commit. A result that is not stored rolls the whole transaction back, including any registration made in it.
- **Fault points.** `before_invoice_registration` (A), `after_invoice_registration` (B), `after_dedup_result` (C), `after_workflow_result` (D), `after_review_item` (E), `before_commit` (F), `after_commit` (G). A to F roll back everything and return `RETRYABLE_FAILURE` with reason `TRANSACTION_ROLLED_BACK` or `REGISTRY_FAILURE`. G returns `RETRYABLE_FAILURE` with reason `COMMIT_OUTCOME_UNCERTAIN`, and a retry returns `IDEMPOTENT_REPLAY` of the committed result. If the write transaction cannot be opened (the write lock stays busy past the busy timeout), nothing has been written and the result is `RETRYABLE_FAILURE` with reason `TRANSACTION_NOT_STARTED`. The three reason codes `TRANSACTION_NOT_STARTED`, `TRANSACTION_ROLLED_BACK` and `COMMIT_OUTCOME_UNCERTAIN` are retryable.
- **Opening the database.** Opening an up-to-date database verifies its schema in a read transaction and takes no write lock, so opening never contends with writers. A write transaction is taken only when a migration must be applied.
- **Business exception policy.** A verified, business-invalid new invoice is registered as seen in the same transaction. Registration is never acceptance.
- **Retention.** Idempotency records are kept indefinitely. There is no expiry or deletion.
- **Concurrency scope.** Threads with separate connections to one database file on one machine. Concurrent identical submissions may repeat provider calls, because there is no reservation mechanism. No multi-machine, distributed, or production-scale claim.
- **Out of scope.** FastAPI, n8n, webhooks, dashboard, extraction caching, automatic key expiry, financial approval, payment.
- Test identifiers: PER-001 to PER-041.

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

| Requirement | Evidence | Tests / artifacts | Coverage (through Day 002 Task 003) |
| --- | --- | --- | --- |
| REQ-001 | Local TXT/PDF ingestion and foundation pipeline | ING-001–ING-018, E2E-001–E2E-004 | Implemented for local ingestion and offline foundation flow |
| REQ-002 | Content identity preserved through the pipeline | ING-010–ING-012, EXT-016, VER-009, VER-010, E2E-012 | Implemented for identity assignment and pipeline identity checks |
| REQ-003 | Domain schemas and provider response models | EXT-001, EXT-002, EXT-005–EXT-008, E2E-006 | Implemented for extraction schema validation |
| REQ-004 | Explicit missing and uncertain fields | EXT-003, VER-008, VER-020, VER-028, E2E-009 | Implemented at extraction, verification, and pipeline completeness level |
| REQ-005 | Independently located quotes; derived offsets | EXT-001, EXT-019, VER-004, VER-011–VER-013 | Implemented for supported evidence location |
| REQ-006 | Schema validity is not verification | EXT-018, VER-003, VER-024, E2E-007 | Implemented for schema-valid incorrect claims |
| REQ-007 | Independent source-label checks for documented layouts | VER-001, VER-002, VER-005–VER-007, E2E-008, E2E-010 | Partial: in-document field verification only; cross-document business checks remain unimplemented |
| REQ-008 | Exact-file identity, business-level duplicates, conflicts, idempotency | ING-010–ING-012, DUP-001–DUP-029 | Implemented for the in-memory scope only: no persistence, no distributed idempotency, invoice-level identity only |
| REQ-009 | Incomplete or unverified results require review | E2E-004–E2E-010, VER-028, BUS-007–BUS-010, WF-005–WF-010, WF-020, WF-031 | Partial: pipeline, business, and workflow routing create in-memory review items; no review UI, no persistent queue |
| REQ-010 | In-memory pipeline, verification, and business validation metadata | EXT-001, EXT-026, VER-027, E2E-013, BUS-013, BUS-022, WF-031, WF-032 | Partial: in-memory evidence and ordered workflow events only; no audit store |
| REQ-011 | Provider failure cannot yield a verified document | EXT-028, VER-023, E2E-005, E2E-006, BUS-008, WF-011, WF-012, WF-030 | Implemented for extraction, verification, pipeline, business-gate, and workflow fail-closed handling |
| REQ-012 | Placeholders, ignore rules, redacted errors | EXT-022, `tests/unit/test_repository_safety.py` | Implemented for repository hygiene |
| REQ-013 | Untrusted instructions remain inert | EXT-017, VER-021, E2E-011 | Implemented for documented fixtures; not a complete prompt-injection defense |
| REQ-014 | No payment path; verification and business validation are not approval | VER-026, E2E-014, BUS-015, WF-035 | Partial: prohibition recorded and enforced in report, result, and review item types (`Literal[False]`); no payment subsystem exists |
| REQ-015 | Shared `.env` loading, precedence, malformed-input errors, secret redaction, offline test isolation, LF fixtures | CFG-001–CFG-017, `tests/unit/test_repository_safety.py` | Implemented for local configuration; live execution not exercised by tests |
| REQ-016 | Verified input gate: evidence-based, not flag-based; structural vs source-verification routing | BUS-007–BUS-010, BUS-016, BUS-017, BUS-022 | Implemented for the documented synthetic scope |
| REQ-017 | `business-policy-v1` rules RULE-001 to RULE-005 | BUS-001–BUS-006, BUS-011, BUS-012, BUS-018–BUS-020 | Implemented as a demonstration policy only; no duplicate, tax, installment, partial-payment, or amendment logic |
| REQ-018 | Structured traceable results; extraction error vs business exception; no approval | BUS-001–BUS-025 | Implemented in memory; no persistence, no review UI, no workflow routing |
| REQ-019 | Verified-only identity; exact vs business duplicate; conflicts; precedence | DUP-001–DUP-012, DUP-021–DUP-023, DUP-026–DUP-028 | Implemented for `dedup-policy-v1`, in memory; no fuzzy vendor matching, no production-grade vendor identity |
| REQ-020 | Idempotency key, canonical fingerprint, replay, key conflict, atomicity | DUP-013–DUP-016, DUP-018, DUP-024, DUP-025 | Implemented in process memory only; not distributed, not persistent, not exactly-once across restarts |
| REQ-021 | Audit evidence, registry failure handling, no overwrite, provider independence, no approval | DUP-011, DUP-012, DUP-017, DUP-019, DUP-020, DUP-025–DUP-027 | Implemented in memory; no audit store |
| REQ-022 | Deterministic state machine over existing components; stage statuses; provider independence | WF-001, WF-028, WF-029, WF-034, WF-035 | Implemented in process memory; no persistence, no web framework, no n8n |
| REQ-023 | `workflow-policy-v1` routing precedence, fail-closed handling, exception categories, retry disposition | WF-001–WF-020, WF-026, WF-030, WF-033 | Implemented as a demonstration policy; no automatic retry |
| REQ-024 | Workflow request fingerprint, replay, key conflicts, recovery after registration | WF-021–WF-025, WF-027, WF-036, WF-038, WF-039 | Implemented in process memory only; ledger and registry are separate stores; not distributed, not exactly-once |
| REQ-025 | Ordered execution evidence, result invariants, review items without approval | WF-020, WF-025, WF-031, WF-032, WF-035, WF-040 | Implemented in memory and persisted by the SQLite ledger (Day 003); no human approval interface |
| REQ-026 | Persistent invoice identity, uniqueness by constraint, exact Decimal | PER-004, PER-008, PER-010, PER-011, PER-012, PER-013, PER-014, PER-033 | Implemented for SQLite, single file, local machine |
| REQ-027 | Persistent deduplication results and replay | PER-012 to PER-014, PER-028, PER-037 | Implemented for SQLite; in-memory registry unchanged |
| REQ-028 | Durable workflow idempotency, conflicts, no provider call on replay, indefinite retention | PER-015 to PER-018, PER-029, PER-033 | Implemented for SQLite; no expiry by design |
| REQ-029 | Persistent executions and ordered events, lossless round trip | PER-005, PER-007, PER-028, PER-031 | Implemented for SQLite |
| REQ-030 | Persistent review items, unique, linked, not duplicated | PER-006, PER-009, PER-015, PER-024 | Implemented for SQLite; no approval interface or queue |
| REQ-031 | Atomic finalization in one SQLite transaction, recheck inside it, no network inside | PER-019 to PER-022, PER-032, PER-035 | Implemented for the SQLite stores sharing one connection; not distributed |
| REQ-032 | Rollback A to F, uncertain commit G, three outcomes distinguished | PER-019 to PER-023, PER-035 | Implemented and tested at seven injected fault points; not complete crash recovery |
| REQ-033 | Restart recovery by reopen and by separate process | PER-004, PER-015, PER-033 | Tested with reopened connections and one separate-process restart on Windows |
| REQ-034 | Integrity: foreign keys, constraints, independent SQL checks, malformed data rejected | PER-009 to PER-011, PER-027, PER-028, PER-036, PER-038 | Implemented and verified by independent SQL |
| REQ-035 | Concurrent submissions with separate connections | PER-024 to PER-026, PER-034 | Tested with threads and separate connections on one machine; provider calls may repeat; no production-scale claim |
| REQ-036 | Schema versioning, migrations, newer schema rejected | PER-001 to PER-003 | Implemented; one migration (version 1) exists |
| REQ-037 | Safe failure mapping, in-memory preserved, no documents stored, no approval, no tracked database files | PER-027, PER-030, PER-031, PER-037, PER-039, PER-040 | Implemented; not a privacy-safe production store |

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

## Workflow test identifiers

Expected routing outcomes are written in the test source and in `tests/fixtures/expected/business-scenarios.json`, independently of the workflow code. Every test runs the real ingestion, extraction orchestration, semantic verification, business validation, deduplication, and workflow routing. Only the provider boundary and explicitly injected fault boundaries are replaced.

| ID | Check |
| --- | --- |
| WF-001 | A fully valid contract and invoice are `READY_FOR_HUMAN_REVIEW`; the invoice is registered; one review item exists |
| WF-002 | Genuine overbilling is `BUSINESS_EXCEPTION`; the business report is preserved |
| WF-003 | Genuine underbilling is `BUSINESS_EXCEPTION` |
| WF-004 | A currency mismatch is `BUSINESS_EXCEPTION` and the amount rule is blocked |
| WF-005 | A vendor mismatch is `BUSINESS_EXCEPTION` |
| WF-006 | A contract reference mismatch is `BUSINESS_EXCEPTION` |
| WF-007 | A schema-valid incorrect AI extraction is `SOURCE_VERIFICATION_REQUIRED`; business rules and deduplication do not run; nothing is registered |
| WF-008 | Fabricated evidence is `SOURCE_VERIFICATION_REQUIRED`; nothing is registered |
| WF-009 | Missing required information is `SOURCE_VERIFICATION_REQUIRED` with `MISSING_INFORMATION` |
| WF-010 | Ambiguous source evidence is `SOURCE_VERIFICATION_REQUIRED` with `AMBIGUOUS_EVIDENCE` |
| WF-011 | An invalid contract is `PROCESSING_FAILED`; no provider call, nothing registered |
| WF-012 | An invalid invoice is `PROCESSING_FAILED`; nothing registered |
| WF-013 | A provider timeout is `RETRYABLE_FAILURE` |
| WF-014 | A provider rate limit is `RETRYABLE_FAILURE` |
| WF-015 | A provider authentication failure is `PROCESSING_FAILED`, not retryable, intervention required |
| WF-016 | A malformed provider response is `PROCESSING_FAILED` with `INVALID_PROVIDER_RESPONSE` |
| WF-017 | An exact-file duplicate is `DUPLICATE_BLOCKED`; no second record and no second review item |
| WF-018 | A business-level duplicate is `DUPLICATE_BLOCKED` |
| WF-019 | A conflicting duplicate is `DUPLICATE_CONFLICT`; the original record is unchanged |
| WF-020 | A business exception and a duplicate conflict are both preserved in the result and the review item |
| WF-021 | The same key and the same request is an idempotent replay referencing the original execution |
| WF-022 | The same key with a different invoice is `IDEMPOTENCY_CONFLICT` |
| WF-023 | The same key with a different contract is `IDEMPOTENCY_CONFLICT` |
| WF-024 | The same key under a different business, deduplication, or workflow policy version is `IDEMPOTENCY_CONFLICT` |
| WF-025 | A replay creates no invoice record and no review item |
| WF-026 | A registry failure is `RETRYABLE_FAILURE` and never a success outcome; nothing is stored |
| WF-027 | A failure after registration is retryable and recovers without a second record and with exactly one review item |
| WF-028 | Invalid state transitions are rejected explicitly |
| WF-029 | Blocked and skipped stages are never marked completed |
| WF-030 | An unknown component outcome fails closed to `PROCESSING_FAILED` |
| WF-031 | Evidence references the correct document identities and component references |
| WF-032 | State transition evidence is ordered, consecutive, and consistent |
| WF-033 | Retry eligibility and intervention are explicit for every exception category |
| WF-034 | Execution is provider-independent; the package imports no provider, framework, database, or n8n modules |
| WF-035 | No result, event, or review item carries financial approval or a payment action |
| WF-036 | Concurrent submissions with the same key create exactly one record, one ledger entry, and one review item |
| WF-037 | A document that changes between the identity check and processing fails closed |
| WF-038 | Non-terminal results are not stored and do not consume the key |
| WF-039 | A replay and a key conflict make no provider call (observed with a counting provider) |
| WF-040 | The offline workflow demo is reproducible, labels its output simulated, and reports registry size and review item count per step |

## Persistence test identifiers

Expected rows, counts, and outcomes are written as literals in the tests or come from the JSON fixtures. Persistence is verified with independent SQL through a separate, fresh read-only connection that does not use the stores under test. Transaction tests use real SQLite files in temporary directories; only the provider and the named fault points are replaced. Every restart test closes the connections and constructs new service instances.

| ID | Check |
| --- | --- |
| PER-001 | A new database is created with the six tables, the expected indexes, and schema version 1 |
| PER-002 | Repeated initialization is safe and changes nothing |
| PER-003 | A newer schema, a tampered migration record, and a foreign non-AWRE database are rejected without being modified |
| PER-004 | A registered invoice survives closing and reopening, with the same values |
| PER-005 | A workflow terminal result persists and reloads equal |
| PER-006 | A review item persists, is linked to its execution, and reloads equal |
| PER-007 | Events persist in order with consecutive sequence numbers and reload in order |
| PER-008 | Decimal values round-trip exactly, including trailing zeros and more than two decimal places |
| PER-009 | Foreign keys are enforced on every connection, including a deferred one checked at commit |
| PER-010 | A second record with the same business identity is rejected by the database itself |
| PER-011 | A second record with the same content hash is rejected by the database itself |
| PER-012 | An exact-file duplicate is classified after a reopen and registers nothing |
| PER-013 | A business duplicate is classified after a reopen and registers nothing |
| PER-014 | A conflicting duplicate is classified after a reopen, names the conflict, and leaves the original record unchanged |
| PER-015 | The same key and request replay the stored result after a reopen, with no second review item |
| PER-016 | The same key with a different invoice is an idempotency conflict after a reopen |
| PER-017 | The same key with a different contract is an idempotency conflict after a reopen |
| PER-018 | The same key under a different policy version is an idempotency conflict after a reopen |
| PER-019 | A failure at fault points A and B leaves no persisted row |
| PER-020 | A failure at fault points C and D leaves no persisted row |
| PER-021 | A failure at fault point E leaves no persisted row |
| PER-022 | A failure at fault point F leaves no persisted row and is reported as rolled back |
| PER-023 | A failure at fault point G is reported as uncertain, the rows are committed, and a retry replays them without duplicates |
| PER-024 | Concurrent identical requests with one key store one execution, one invoice, and one review item |
| PER-025 | Concurrent different requests with one key store one execution and report the others as conflicts |
| PER-026 | Concurrent different keys with one invoice identity register one invoice and block the others |
| PER-027 | Database failures map to explicit failure results and never to success |
| PER-028 | Malformed or inconsistent stored data is rejected when loaded |
| PER-029 | A replay after a reopen makes no provider call |
| PER-030 | In-memory behavior is preserved when no finalization boundary is configured |
| PER-031 | No stored row, result, or review item carries an approval or payment action |
| PER-032 | No provider or network call happens while a write transaction is open |
| PER-033 | A separate operating-system process restart replays a result committed by another process |
| PER-034 | Lock contention beyond the busy timeout is an explicit, bounded failure |
| PER-035 | Each fault point A to G yields the documented outcome class and the documented persisted state |
| PER-036 | `integrity_check` and `foreign_key_check` are clean after the workloads |
| PER-037 | The in-memory and SQLite backends give the same routing outcomes for the same scenarios |
| PER-038 | Hostile text in stored values is handled by parameterized SQL and round-trips |
| PER-039 | Database files, journals, and WAL files are ignored by Git |
| PER-040 | Domain, routing, and workflow modules do not import `sqlite3` |
| PER-041 | The offline persistence demo runs on a temporary database with simulated extraction, matches the expected table written as literals, is reproducible, and leaves nothing behind |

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
