# ADR-014: Idempotency and replay policy

- Status: Accepted (in-memory scope)
- Date: 2026-12-20
- Task: Day 002 Task 002
- Requirements: REQ-020, REQ-021
- Related: ADR-013 (business identity and deduplication)

## Context

A caller can submit the same request twice: a network retry, a user double-click, a workflow engine redelivering a message. Duplicate *detection* (ADR-013) classifies the second submission as a duplicate, which is correct but changes the answer the caller sees. A retry should instead see the **original** answer. An explicit idempotency key gives the caller that guarantee and lets the system tell "the same request again" from "a different request that happens to look similar".

## Decision

### 1. Key

The caller supplies the key. It must match `^[A-Za-z0-9._:\-]{1,128}$`. The service never trims, truncates, or repairs a key. Anything else raises `InvalidIdempotencyKeyError` before any registry access. The key is an opaque caller identifier, not a secret.

### 2. Canonical request fingerprint

```
fingerprint = SHA-256( UTF-8( canonical JSON of
  {"schema": "awre-dedup-request-v1",
   "document_sha256": <ingestion content hash>,
   "policy_version": "dedup-policy-v1"} ) )
canonical JSON = sorted keys, separators (",", ":"), ASCII
```

The fingerprint comes from ingested bytes only. It does not include the filename, the provider, the model, or any AI-extracted value. Therefore:

- the same bytes under another filename are the same request
- a re-extraction that returns different model output for the same bytes is still the same request
- a different file is a different request

The tests build the same canonical string by hand and compare, so the format is checked independently of the implementation.

### 3. Behavior

| Key state | Request | Result | Registry |
| --- | --- | --- | --- |
| unseen | any | normal classification (ADR-013) | `NEW_INVOICE` registers one record |
| stored | same fingerprint | `REPLAYED`: the original result, a fresh execution ID, `original_execution_id` set, reason `IDEMPOTENT_REPLAY` | not mutated |
| stored | different fingerprint | `IDEMPOTENCY_CONFLICT` / `KEY_CONFLICT`, names the original execution | not mutated, request not classified |

A different key with the same invoice identity is not a replay. It runs duplicate detection and may be `EXACT_FILE_DUPLICATE`, `BUSINESS_DUPLICATE`, or `CONFLICTING_DUPLICATE`.

A replay is checked before the verified input gate. Replaying means returning a stored answer, not re-evaluating the input.

### 4. What is stored

Terminal results are stored under the key, together with the fingerprint:

- `NEW_INVOICE`
- `EXACT_FILE_DUPLICATE`
- `BUSINESS_DUPLICATE`
- `CONFLICTING_DUPLICATE`

Non-terminal results are **not** stored and do not consume the key:

- `VERIFICATION_REQUIRED`: the cause is fixable (re-extract, correct the input), so a retry on the same key must be able to proceed. It also means a bad extraction cannot permanently block a key.
- `DEDUPLICATION_FAILED`: the registry failed, so no answer exists to replay.
- `IDEMPOTENCY_CONFLICT`: the caller made a mistake. The original result stays authoritative.

A request with no ingested document has no fingerprint. It is `VERIFICATION_REQUIRED`, is not stored, and cannot conflict.

### 5. Failure and retry

- A `RegistryError` at any step yields `DEDUPLICATION_FAILED`, `idempotency_outcome = NOT_RECORDED`, `registry_size_after = None`, and no success classification.
- Registry writes are staged and applied only when the transaction exits cleanly. A failure at any step, including after the record was staged, leaves the registry as it was (DUP-017 tests every operation including commit).
- The caller may retry the same key. Because nothing was stored, the retry runs as a first execution.
- Exceptions that are not `RegistryError` are not mapped to any outcome. They propagate, the transaction rolls back, and the lock is released (DUP-017).

### 6. Atomicity

The key lookup, classification reads, registration, and result storage happen in one registry transaction. The in-memory registry holds one process-wide lock for the whole transaction and applies the staged writes only on a clean exit. Concurrency tests (DUP-018) run 12 to 16 threads with a registry that injects latency into every read, so that a check-then-register race would be exposed. They observed exactly one `NEW_INVOICE` and one registry record for concurrent submissions of the same invoice, of equivalent files, and of one shared key.

The registry independently enforces uniqueness of identity digest, content hash, and idempotency key, so even a faulty service cannot create two records for one identity.

## Scope and honest limits

This is **process-local, in-memory idempotency**.

- It is not persistent. A restart forgets every key, record, and stored result. A replay after a restart is treated as a first execution.
- It is not distributed. Two processes or machines have separate registries and can both register the same invoice.
- It is not exactly-once processing. It makes one registry mutation idempotent within one process. Whatever a downstream step does with a `NEW_INVOICE` result must be made idempotent by that step, for example by keying on `idempotency_key` or `registered_record_id`. A replay of a `NEW_INVOICE` result still says `NEW_INVOICE`; `registered` is `False` on that execution, so consumers can tell the registry was not mutated again.
- There is no key expiry or garbage collection. Stored results live as long as the registry object.
- The lock is a single process-wide lock, so throughput is serialized. That is acceptable for a demonstration registry and is not a scalability claim.

A persistent or distributed registry would need to provide the same transaction contract (atomic check-and-register, uniqueness constraints, rollback) over a real store. That is deliberately not implemented in this task.

## Alternatives rejected

- **Fingerprint over extracted values.** Would make the request depend on the model and could turn a retry into a conflict.
- **Fingerprint including the filename.** The same bytes renamed would conflict with their own key.
- **Store every result, including failures.** A transient registry failure or fixable verification problem would permanently poison the key.
- **Let a key conflict overwrite the stored result.** Destroys the original answer and hides caller bugs.
- **Time-based idempotency windows.** No time source or expiry requirement exists yet.
