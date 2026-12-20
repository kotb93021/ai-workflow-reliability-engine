# ADR-017: SQLite persistence

- Status: Accepted (single file, single machine, synthetic data)
- Date: 2026-12-20
- Task: Day 003 Task 001
- Requirements: REQ-026, REQ-027, REQ-028, REQ-029, REQ-030, REQ-034, REQ-035, REQ-036, REQ-037
- Related: ADR-014 (invoice idempotency), ADR-016 (workflow idempotency and recovery), ADR-018 (atomic finalization)

## Context

Until Day 002 Task 003 the invoice registry, the workflow ledger and the review items lived in process memory. A restart forgot every invoice, every idempotency key and every review item, so "the same key replays the original result" and "a duplicate is blocked" held only while one process stayed alive. Day 003 Task 001 makes that state durable.

The project is a reliability exercise on synthetic documents. It needs a store that is real enough to test transactions, constraints, restarts and concurrency, costs nothing, adds no dependency and needs no server.

## Decision

### 1. Engine

Python's standard-library `sqlite3`. No ORM, no new dependency, no paid service, no server. SQLite code lives only in `src/awre/persistence/`. The domain, routing and workflow packages do not import `sqlite3` or `awre.persistence` (PER-040 checks this with `ast`).

### 2. Connection settings (applied to every connection)

| Setting | Value | Why |
| --- | --- | --- |
| `isolation_level` | `None` | Python never opens a transaction implicitly. The stores issue `BEGIN IMMEDIATE`, `SAVEPOINT`, `COMMIT` and `ROLLBACK` themselves, so the transaction boundary is explicit and readable. |
| `PRAGMA foreign_keys` | `ON`, read back and verified | Off by default in SQLite. A connection that cannot enable it is refused (`DatabaseOperationError`). |
| `busy_timeout` | 5000 ms default, configurable | A bounded wait for another connection's write lock. Beyond it the operation fails with `DatabaseBusyError`. There is no retry loop. |
| `journal_mode` | `WAL` | Readers do not block the writer. The mode is persistent in the file. |
| `synchronous` | `FULL` | A committed transaction is flushed before `COMMIT` returns. Power-loss behavior was **not** tested; this is the setting, not a verified guarantee. |
| Threading | one connection per thread, `check_same_thread` left on | Concurrent work opens one connection per thread. Connections are not shared. |
| Write transaction | `BEGIN IMMEDIATE` | The write lock is taken up front. A recheck inside the transaction therefore sees the latest committed state and cannot be invalidated by another writer. |

Only file databases are accepted. `:memory:`, empty paths and `file:` URIs are rejected, because a private in-memory database cannot be shared between connections and would silently defeat the concurrency model.

### 3. Schema (version 1)

```mermaid
erDiagram
    invoice_records ||--o{ deduplication_executions : "registered_record_id / existing_record_id"
    deduplication_executions ||--|| invoice_records : "registered_by_execution_id (deferred)"
    deduplication_executions ||--o{ workflow_executions : "deduplication_execution_id"
    workflow_executions ||--o{ workflow_events : "workflow_execution_id"
    workflow_executions ||--o| review_items : "workflow_execution_id (unique)"
    review_items }o--o| invoice_records : "existing_record_id"
    workflow_executions }o--o| review_items : "review_item_id (deferred)"
    schema_migrations {
        int version PK
        text name
        text checksum
        text applied_at
    }
    invoice_records {
        text record_id PK
        text content_sha256 UK
        text identity_digest UK
        text total_amount "exact decimal text"
        text registered_by_execution_id FK
        text evidence_json
    }
    deduplication_executions {
        text execution_id PK
        text idempotency_key UK "invoice-level namespace"
        text classification "4 stored classes"
        text registered_record_id FK
        text existing_record_id FK
        text report_json
    }
    workflow_executions {
        text workflow_execution_id PK
        text idempotency_key UK "workflow-level namespace"
        text request_fingerprint
        text routing_outcome "5 stored outcomes"
        text deduplication_execution_id FK
        text review_item_id FK
        int financial_approval "CHECK = 0"
        int payment_action "CHECK = 0"
        text result_json "events omitted"
    }
    workflow_events {
        text workflow_execution_id PK
        int sequence PK
        text stage
        text previous_state
        text next_state
    }
    review_items {
        text review_item_id PK
        text workflow_execution_id UK
        text routing_outcome
        text existing_record_id FK
        int recommendation_only "CHECK = 1"
        text item_json
    }
```

Constraints that matter (all verified by tests that go around the application code):

- `invoice_records.identity_digest` and `content_sha256` are `UNIQUE`: one registered invoice per business identity and per file.
- `deduplication_executions.idempotency_key` and `workflow_executions.idempotency_key` are `UNIQUE`: two separate key namespaces. The workflow derives the invoice-level key as `"wf-" + SHA-256(workflow key)` (ADR-016), so the two never collide by accident.
- `deduplication_executions.classification` allows only the four stored classes (`NEW_INVOICE`, `EXACT_FILE_DUPLICATE`, `BUSINESS_DUPLICATE`, `CONFLICTING_DUPLICATE`). A `CHECK` ties `NEW_INVOICE` to "has a registered record and no existing record".
- `workflow_executions.routing_outcome` allows only the five stored outcomes. `final_state = 'ROUTED'`, `retry_eligible = 0`, `financial_approval = 0`, `payment_action = 0`. A `CHECK` ties "needs a review item" to "has a review item id".
- `review_items.workflow_execution_id` is `UNIQUE`: at most one review item per execution. `recommendation_only = 1`, `financial_approval = 0`, `payment_action = 0`.
- `workflow_events (workflow_execution_id, sequence)` is the primary key.
- The two circular references (an invoice record names the execution that registered it, and an execution names its review item) are `DEFERRABLE INITIALLY DEFERRED`, so they are checked at `COMMIT`. A transaction that leaves a dangling reference cannot commit (PER-009).
- Five explicit indexes (`idx_dedup_registered_record`, `idx_dedup_existing_record`, `idx_workflow_dedup_execution`, `idx_workflow_outcome`, `idx_review_existing_record`) cover the foreign-key lookups. The unique constraints create their own automatic indexes. The full DDL is in `src/awre/persistence/migrations.py`.

### 4. Money and serialization

- `total_amount` is exact decimal text. Only canonical plain-digit text (`1250.00`, `0.000001`) is written or accepted. Exponent notation (`1.25E+3`), `NaN`, and non-canonical text are refused on write and rejected on load. They are not coerced (PER-008, PER-028).
- A `CHECK (typeof(total_amount) = 'text')` exists, but **it does not catch a float**: SQLite's TEXT affinity converts a bound float to text before the check runs. The check guards only against `NULL` and `BLOB`. The actual protection is that the serializer binds `str(Decimal)` and nothing else. This was found while testing, not designed in: the first version of the test assumed the CHECK rejected floats and failed.
- Models are stored as Pydantic JSON of the existing strict, frozen models. `Decimal` is a JSON string. Enums are strings. Tuples are arrays.
- `workflow_executions.result_json` holds the result **without** its events. `workflow_events` is the only copy of the events, so there is one authoritative source.
- Loading re-validates with the same models and cross-checks every denormalized column (outcome, fingerprint, policy versions, hashes, flags, ids) against the validated JSON. Anything malformed or inconsistent raises `StoredDataError`, which the stores surface as `RegistryError` or `LedgerError` (PER-028).
- **Not stored:** source documents, raw provider responses, secrets. **Stored:** verification evidence including quoted source text from the synthetic documents. This is not a privacy-safe production store; see limits.

### 5. Migrations

- Versioned, forward only, checksummed. `schema_migrations(version, name, checksum, applied_at)`.
- Applying migrations is one `BEGIN IMMEDIATE` transaction. SQLite DDL is transactional, so a failing migration leaves nothing behind (tested with a deliberately broken migration).
- A database **newer** than the code, a recorded migration with an unknown version or a different checksum, a gap in the history, and a **foreign** database (tables but no AWRE history) are all rejected with `SchemaVersionError` / `NotAnAwreDatabaseError` before anything is modified. A file that is not a database at all is `StoredDataError` and is not overwritten. There is no silent delete, recreate, or "repair" (PER-003).
- Opening an **up-to-date** database verifies its history in a read transaction and takes **no write lock**. A write transaction is taken only when a migration must be applied, and the history is checked again under that lock. (The first version always took the write lock on open; the concurrency test with a 1 ms busy timeout exposed that opening the database contended with writers.)

### 6. Behavior kept from the in-memory stores

`SqliteRegistry` implements `DeduplicationRegistry` and `SqliteWorkflowLedger` implements `WorkflowLedger`, so `DeduplicationService` and `WorkflowService` run unchanged. Records are immutable and never overwritten. A duplicate identity or content hash raises `RecordExistsError`; a second result under one key raises `IdempotencyKeyExistsError`; the ledger is first-writer-wins and returns the stored entry with `created=False`. Only the five stored terminal outcomes are stored. Failures, conflicts and replays are returned, not stored. A business-invalid verified invoice is still registered as "seen", exactly as in memory (ADR-013).

PER-037 runs a ten-step scenario on both backends and compares routing outcome, idempotency outcome, reason codes, duplicate classification, review-item creation, retry flag, exception category and the ordered event stages. They agree.

### 7. Idempotency retention

Idempotency records are kept indefinitely. There is no expiry, no cleanup job and no deletion path. This is deliberate: expiry would let an old key be reused for a different request and silently turn a conflict into a fresh execution. Automatic key expiry is out of scope and not implemented.

### 8. Error mapping

`sqlite3.Error` is translated at one place into `IntegrityViolationError`, `DatabaseBusyError`, `StoredDataError` or `DatabaseOperationError`. The stores map those to `RegistryError` / `LedgerError`, which the existing services already treat as retryable failures, never as success. A closed connection, a missing table, a held write lock and a corrupted row each give an explicit `RETRYABLE_FAILURE` or a ledger failure, and write nothing (PER-027, PER-034).

## Alternatives rejected

- **An ORM or a third-party SQLite wrapper.** A new dependency, and it would hide the transaction boundary that this task exists to make explicit.
- **A server database.** Not free to run for a learning project, and it would hide the single-file concurrency semantics the tests are built to observe.
- **Storing results as opaque blobs only.** Constraints and independent SQL verification need real columns for identity, key and outcome.
- **Storing the full source document.** Not needed to replay or deduplicate, and it would widen the privacy surface.
- **Key expiry.** See section 7.

## Scope and honest limits

- **One database file on one machine.** WAL requires shared memory between processes on the same host. Network filesystems are not supported and were not tested.
- **Tested concurrency:** threads, each with its own connection, in one process (4 workers), plus separate processes in sequence. Not tested: many concurrent processes, other hosts, sustained load.
- **Synthetic data only.** Evidence quotes are stored in plain text. There is no encryption, no access control, no retention policy for personal data, no backup or restore procedure, no schema downgrade. This is **not** a privacy-safe production store.
- **Durability** depends on `synchronous=FULL` and the operating system and hardware. Power loss and disk-full behavior were not tested. Abrupt process death (`os._exit`) was (PER-033).
- **Windows 10 with CPython 3.12 only** in this session. The Linux and macOS paths were not run.
- **Not exactly-once.** See ADR-018.
- Static analysis (`ruff`, `mypy`) was **not run**; neither tool is installed here.
