# ADR-016: Workflow idempotency and recovery

- Status: Accepted (in-memory scope)
- Date: 2026-12-20
- Task: Day 002 Task 003
- Requirements: REQ-024, REQ-025
- Related: ADR-014 (deduplication idempotency), ADR-015 (workflow state and routing)

## Context

ADR-014 made the invoice registry idempotent for one invoice. The workflow takes two documents and several components, and a caller retrying the workflow must get the original answer without repeating side effects. The workflow therefore needs its own idempotency layer, and must say what happens when a failure falls between two stores.

## Decision

### 1. Key

The caller supplies one key per workflow request. It is validated with the same rules as the deduplication key (`^[A-Za-z0-9._:\-]{1,128}$`) before any side effect. An invalid key raises `InvalidIdempotencyKeyError`; no provider call, ledger write or registry write happens.

### 2. Workflow request fingerprint

```
fingerprint = SHA-256( UTF-8( canonical JSON of
  {"schema": "awre-workflow-request-v1",
   "contract_sha256": <ingestion content hash of the contract>,
   "invoice_sha256": <ingestion content hash of the invoice>,
   "business_policy_version": "business-policy-v1",
   "dedup_policy_version": "dedup-policy-v1",
   "workflow_policy_version": "workflow-policy-v1"} ) )
canonical JSON = sorted keys, separators (",", ":"), ASCII
```

- The two documents are separate named components: swapping contract and invoice changes the fingerprint.
- Any component changing changes the fingerprint, including each policy version.
- It contains no AI claims, no model or provider name, no filename and no path. Re-extraction that returns different model output for the same bytes is the same request.
- Unit tests rebuild the canonical string by hand and compare (`test_fingerprint_matches_an_independently_written_canonical_form`), and show that each component alters the result.

The invoice-level deduplication key is derived as `"wf-" + SHA-256(workflow key)`. It is a valid deduplication key, is deterministic, and keeps the two idempotency layers from being the same record by accident.

### 3. Order of operations

1. Validate the key.
2. Identify both documents locally (ingestion). No provider call.
3. Compute the fingerprint.
4. Read the ledger. Same key and same fingerprint: `IDEMPOTENT_REPLAY`. Same key and a different fingerprint: `IDEMPOTENCY_CONFLICT`. **Both are decided before any provider call** (WF-039).
5. Run the pipeline for each document, business validation, duplicate classification, routing.
6. Commit the result and its review item to the ledger when the outcome is a stored outcome.

### 4. Outcomes and storage

| Outcome | Stored in ledger | Consumes the key |
| --- | --- | --- |
| `READY_FOR_HUMAN_REVIEW` | yes | yes |
| `SOURCE_VERIFICATION_REQUIRED` | yes | yes |
| `BUSINESS_EXCEPTION` | yes | yes |
| `DUPLICATE_BLOCKED` | yes | yes |
| `DUPLICATE_CONFLICT` | yes | yes |
| `RETRYABLE_FAILURE` | no | no |
| `PROCESSING_FAILED` | no | no |
| `IDEMPOTENCY_CONFLICT` | no | no |
| `IDEMPOTENT_REPLAY` | no (the original stays authoritative) | no |

Failures are not stored, so a retry after a transient problem runs as a first execution. A stored result is a decision for exactly that request. This has a consequence that is a deliberate trade-off: after a `SOURCE_VERIFICATION_REQUIRED` result the key is consumed, and correcting a document changes the fingerprint, so a corrected resubmission under the **same** key is an `IDEMPOTENCY_CONFLICT`. The caller uses a new key. The alternative (not storing it) would let a retry create a second review item for the same case.

A replay returns the original outcome, a new execution ID, the original execution ID and original outcome, `idempotency_outcome = REPLAYED`, stage results marked `REPLAYED`, no new review item and no registry change. `invoice_registered_by_this_execution` is false on a replay even though the copied deduplication report records the original registration.

### 5. Retry behavior

| Failure | Outcome | Stored | What a retry with the same key does |
| --- | --- | --- | --- |
| Provider timeout, rate limit, unavailable | `RETRYABLE_FAILURE` | no | Runs again as a first execution. Provider calls occur again. |
| Provider authentication or configuration | `PROCESSING_FAILED` | no | Fails the same way until a person fixes the cause. Not marked retryable. |
| Ingestion failure | `PROCESSING_FAILED` | no | Same, until the document is replaced. A replaced document is a different request, but since nothing was stored the key is free. |
| Registry failure | `RETRYABLE_FAILURE` | no | Runs again. The registry rolled back, so nothing was registered. |
| Ledger read failure | `RETRYABLE_FAILURE` (`LEDGER_FAILURE`) | no | No provider call was made. Runs again. |
| Ledger commit failure **after** the invoice was registered | `RETRYABLE_FAILURE` with `LEDGER_FAILURE` and `FAILED_AFTER_REGISTRATION` | no | See section 6. |

No retry is automatic. `retry_eligible` tells a caller that a retry is safe; the workflow does nothing on its own.

### 6. Recovery after registration

The ledger and the registry are separate stores with separate locks. The registry transaction (ADR-014) commits when deduplication finishes; the ledger commit happens afterwards. If the ledger commit fails, the invoice is already registered and the workflow result is not stored. The result is `RETRYABLE_FAILURE` with the extra reason `FAILED_AFTER_REGISTRATION`.

A retry with the same key:

- re-runs ingestion, extraction and verification, so **provider calls occur again** (asserted by a call count in the test);
- reaches the deduplication result by **replay**, because the registry already holds the derived invoice key: the deduplication stage is `REPLAYED`, `idempotency_outcome` is `REPLAYED`, and the original classification is kept (it is not reclassified as a duplicate of itself);
- creates **no second registry record**;
- creates **exactly one review item**, because the first execution never committed one.

This is recovery by re-execution plus idempotent registration. It is not a transaction across both stores.

### 7. Concurrency

The ledger commit is first-writer-wins under one lock. If two executions with the same key finish at once, the loser's commit returns the winner's entry and the loser returns a replay or a conflict. Tests run 12 concurrent threads (WF-036: different keys for the same invoice register once; one shared key stores one entry and one review item). Registry uniqueness (ADR-014) is what makes concurrent different-key submissions safe.

## Scope and honest limits

- **In memory and process local.** A restart forgets every key, ledger entry and review item.
- **Not distributed.** Two processes have separate ledgers and registries.
- **Not exactly-once.** There is no cross-store atomicity. A crash or a ledger failure between the registry commit and the ledger commit is recovered by retry as described above; a process kill in that window loses the ledger state along with everything else.
- **Provider calls may recur.** A replay and a key conflict make no provider call. A retry after a failure, including after registration, does. Extraction is not memoized.
- **No expiry.** Keys live as long as the ledger object.
- **One process-wide lock.** Throughput is serialized. That is acceptable for a demonstration ledger and is not a scalability claim.

A persistent implementation would need a real store that offers an atomic "register invoice and store result" operation, or an outbox pattern, plus key expiry and a decision about memoizing extraction. None of that is implemented.

## Alternatives rejected

- **Reusing the deduplication key as the workflow key.** The two layers answer different questions, and the workflow key covers the contract as well.
- **Storing failures.** A transient failure would poison the key.
- **Including AI-extracted values in the fingerprint.** Model non-determinism would turn a retry into a conflict.
- **Claiming exactly-once by registering inside the ledger lock.** It would couple the two stores' locks and still not survive a restart; it would also make the claim larger than what is verified.
