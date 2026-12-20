# ADR-015: Workflow state and routing policy

- Status: Accepted (in-memory, demonstration policy)
- Date: 2026-12-20
- Task: Day 002 Task 003
- Requirements: REQ-022, REQ-023, REQ-025
- Related: ADR-004 (human oversight), ADR-012 (business validation), ADR-013 (deduplication), ADR-016 (workflow idempotency)

## Context

Day 001 and Day 002 Tasks 001 and 002 produced three independent components: the foundation pipeline (ingestion, extraction, semantic verification), business validation, and duplicate detection. Each returns its own outcome. Something has to combine those outcomes for one contract and one invoice into a single, explainable decision, and it must do so without re-implementing any component and without letting an unexpected result turn into a success.

## Decision

### 1. Package and dependencies

`awre.workflows` (`states`, `decisions`, `models`, `routing`, `ledger`, `service`) holds the orchestration. It calls the existing `FoundationPipeline`, `BusinessValidationService` and `DeduplicationService` through narrow protocols and duplicates none of their logic. It does not import a provider SDK, a web framework, a database client or n8n (WF-034 scans the imports with `ast`). The entry point is `WorkflowService.run(contract_path, invoice_path, idempotency_key)`. It is deterministic given the same component results; wall-clock durations are the only non-deterministic values.

### 2. States and the transition table

| From | Allowed next states |
| --- | --- |
| `RECEIVED` | `INGESTION_COMPLETED`, `ROUTED` |
| `INGESTION_COMPLETED` | `EXTRACTION_COMPLETED`, `ROUTED` |
| `EXTRACTION_COMPLETED` | `SOURCE_VERIFICATION_COMPLETED`, `ROUTED` |
| `SOURCE_VERIFICATION_COMPLETED` | `BUSINESS_VALIDATION_COMPLETED`, `ROUTED` |
| `BUSINESS_VALIDATION_COMPLETED` | `DEDUPLICATION_COMPLETED`, `ROUTED` |
| `DEDUPLICATION_COMPLETED` | `ROUTED` |
| `ROUTED` | none (terminal) |

Every state may go to the next state in order, or straight to `ROUTED` when processing stops early. Backward moves, self-loops and skips of a stage other than by routing raise `InvalidTransitionError`, and the machine's state is unchanged by a rejected move. WF-028 checks all 49 ordered pairs against this table, written out independently in the test.

### 3. Stage statuses

`COMPLETED`, `COMPLETED_WITH_EXCEPTION`, `FAILED`, `BLOCKED`, `SKIPPED`, `REPLAYED`. Contract and invoice have separate results for ingestion, extraction and source verification; business validation, deduplication and routing are per case.

- `SKIPPED`: the stage was not invoked.
- `BLOCKED`: the stage was invoked but could not evaluate (for example business rules behind a failed verification gate).
- `REPLAYED`: the result belongs to an earlier execution (a replay). The stage result references the original execution.

A stage with no recorded result is filled with `SKIPPED` (reason `NOT_EXECUTED`), or `REPLAYED` in a replay. It is never filled with a success status (WF-029).

### 4. Routing policy `workflow-policy-v1`

`routing.decide` is a pure function over the component results. The first matching row wins.

| # | Condition | Outcome |
| --- | --- | --- |
| 1 | A component raised an unexpected error | `PROCESSING_FAILED` |
| 2 | Ingestion failed for either document | `PROCESSING_FAILED` (`INVALID_OR_UNSUPPORTED_DOCUMENT`) |
| 3 | Provider failure for either document | `RETRYABLE_FAILURE` if **every** failure is retryable, otherwise `PROCESSING_FAILED` |
| 4 | Business validation could not run structurally | `PROCESSING_FAILED` |
| 5 | Business gate: source verification required | `SOURCE_VERIFICATION_REQUIRED`; no business rules result, no duplicate classification, no registration |
| 6 | Business outcome not recognized | `PROCESSING_FAILED` |
| 7 | Duplicate report missing or classification not recognized | `PROCESSING_FAILED` |
| 8 | Registry failure | `RETRYABLE_FAILURE` |
| 9 | Duplicate stage reports `VERIFICATION_REQUIRED` | `SOURCE_VERIFICATION_REQUIRED` |
| 10 | Duplicate stage reports a key conflict | `IDEMPOTENCY_CONFLICT` |
| 11 | `CONFLICTING_DUPLICATE` | `DUPLICATE_CONFLICT`, business findings preserved, nothing overwritten |
| 12 | `EXACT_FILE_DUPLICATE` or `BUSINESS_DUPLICATE` | `DUPLICATE_BLOCKED`, no second record, no review item |
| 13 | `NEW_INVOICE` and `BUSINESS_EXCEPTION` | `BUSINESS_EXCEPTION` |
| 14 | `NEW_INVOICE` and `BUSINESS_RULES_PASSED` | `READY_FOR_HUMAN_REVIEW` |

Replay and workflow key conflict are decided by the service from the ledger before any provider call, so they are not rows of the table.

This maps to the assignment's precedence A to H as follows: A is rows 1 to 4; B is rows 5 and 9; C and E are rows 11 and 13 (the business report is carried into the result and into the review item); D is row 12; F is row 14; G is row 13; H is rows 6, 7 and 1.

Properties verified by tests:

- `READY_FOR_HUMAN_REVIEW` is reachable by exactly one combination: business rules passed and a new invoice. This is checked by enumerating every business outcome, every duplicate classification and the missing/unknown values (`test_ready_for_human_review_is_reachable_by_exactly_one_combination`).
- Duplicate classification runs only after the business gate accepted both documents. A source-verification problem therefore never registers an identity.
- Unknown values never default to success: an unrecognized business or duplicate outcome, a missing report, or an empty input all give `PROCESSING_FAILED`.
- `READY_FOR_HUMAN_REVIEW` is a recommendation to a person, not an approval. `financial_approval` and `payment_action` are `Literal[False]` on every result and review item.

### 5. Business exception is registered as seen (demonstration policy)

A verified, new invoice that violates a business rule is classified `BUSINESS_EXCEPTION`. The duplicate stage has already registered it, so a resubmission is `DUPLICATE_BLOCKED` and does not create a second review case (WF-020). This keeps one case per invoice for a person to resolve. Registration means "seen" and never means accepted. A production policy might choose differently (for example hold registration until the exception is resolved); that would need a decision that does not exist yet.

### 6. Exception categories and retry disposition

Fifteen categories. A disposition is a table, not a code path.

| Category | Retryable | Needs intervention |
| --- | --- | --- |
| `INVALID_OR_UNSUPPORTED_DOCUMENT` | no | yes |
| `PROVIDER_AUTHENTICATION` | no | yes |
| `PROVIDER_CONFIGURATION` | no | yes |
| `PROVIDER_TIMEOUT` | yes | no |
| `PROVIDER_RATE_LIMIT` | yes | no |
| `PROVIDER_UNAVAILABLE` | yes | no |
| `INVALID_PROVIDER_RESPONSE` | no | yes |
| `UNSUPPORTED_OR_CONTRADICTED_EXTRACTION` | no | yes |
| `MISSING_INFORMATION` | no | yes |
| `AMBIGUOUS_EVIDENCE` | no | yes |
| `BUSINESS_RULE_VIOLATION` | no | yes |
| `DUPLICATE_INVOICE` | no | no |
| `CONFLICTING_DUPLICATE` | no | yes |
| `IDEMPOTENCY_CONFLICT` | no | yes |
| `REGISTRY_OR_INTERNAL_FAILURE` | only for reason codes `REGISTRY_FAILURE` and `LEDGER_FAILURE` | otherwise yes |

- `retry_eligible` means "a caller may safely retry". The workflow never retries by itself. There is no automatic retry loop.
- Authentication and configuration failures are never marked retryable: repeating the call cannot fix them.
- An unknown provider failure category maps to `REGISTRY_OR_INTERNAL_FAILURE` with no retry. An unknown failure is not assumed to be transient.
- `retry_eligible` is true exactly when the outcome is `RETRYABLE_FAILURE`, enforced by a result invariant.

### 7. Result invariants

`WorkflowResult` validates its own consistency: the final state is `ROUTED`; the last event is the routing event; event sequence numbers are consecutive; each outcome carries the business and duplicate reports it requires; blocked, conflict and replay outcomes never register an invoice; a review item exists exactly for review outcomes; an exception is present except for `READY_FOR_HUMAN_REVIEW` and a replay. If the service builds an inconsistent result, the model rejects it and the service returns `PROCESSING_FAILED` with `RESULT_INVARIANT_VIOLATION`. That is a second layer behind the routing function. A defect in routing therefore cannot silently leak a success result, and the mutation experiments show both layers acting (see the verification record).

### 8. Review items

A review item is created for `READY_FOR_HUMAN_REVIEW`, `SOURCE_VERIFICATION_REQUIRED`, `BUSINESS_EXCEPTION` and `DUPLICATE_CONFLICT`. It holds the reason, document references (identity and hash, never text), verification run IDs and evidence references, input findings, business rule results, duplicate classification, conflicting fields and the existing record. It is stored in the in-memory ledger in the same commit as the stored result. It carries no approval, no payment action and no confidence score. There is no approval interface and no persistent queue.

### 9. Execution evidence

One event per executed stage: sequence, execution ID, stage, subject, previous and next state, outcome, reason codes, related execution ID, elapsed milliseconds. Stages that did not run emit no event. Events contain no document text and no confidence values.

## Alternatives rejected

- **Routing inline in the service.** A pure function over reports can be tested by enumerating combinations; routing scattered through the control flow cannot.
- **Default to `READY_FOR_HUMAN_REVIEW` unless something is wrong.** An unknown future outcome would pass. The policy defaults to `PROCESSING_FAILED`.
- **Running duplicate classification when verification fails.** An unverified identity would register or match on AI claims, which ADR-013 forbids.
- **Retrying inside the workflow.** It would hide a failure, repeat provider calls, and needs a backoff and budget policy that does not exist.
- **One merged contract-and-invoice stage result.** It cannot say which document failed.

## Scope and honest limits

This is a demonstration policy over synthetic documents. It is not an accounting, legal or fraud policy. It is in memory and process local. There is no persistence, no approval workflow, no payment handling and no notification.
