# ADR-018: Atomic workflow finalization

- Status: Accepted (single SQLite file, single machine)
- Date: 2026-12-20
- Task: Day 003 Task 001
- Requirements: REQ-028, REQ-031, REQ-032, REQ-033, REQ-035
- Supersedes (for the persistent mode only): the "no cross-store atomicity" limit in ADR-016 section 6
- Related: ADR-014, ADR-016, ADR-017

## Context

ADR-016 recovered from a failure between the registry commit and the ledger commit by re-execution plus idempotent registration. That recovery is correct but leaves a window in which an invoice is registered and the workflow result is not stored, and a retry repeats the provider calls. With two stores that commit independently there is no way to close the window.

SQLite lets both stores share one connection and therefore one transaction, so for the persistent mode the window can be closed instead of managed.

## Decision

### 1. A storage-neutral boundary

`awre.workflows.finalization` defines `FinalizationBoundary` (a context manager that opens one transaction) and `FinalizationTransaction` (`rollback()`, `active`). It contains no SQL and no storage dependency. `WorkflowService` takes an optional `finalization` argument. **Without it the service is exactly the Day 002 in-memory service** (PER-030, and the unchanged 719 prior tests).

`awre.persistence.SqliteFinalizationBoundary` implements it over a `SqliteSession`. The registry, the ledger and the boundary built by `open_stores()` share **one connection**. That sharing is what makes one transaction cover all the writes. Two stores with their own connections would not be atomic, and the service cannot detect that mistake (documented on the constructor).

### 2. What is inside the transaction

```mermaid
sequenceDiagram
    participant C as Caller
    participant W as WorkflowService
    participant P as Provider (offline or live)
    participant B as Finalization boundary
    participant DB as SQLite (one connection)

    C->>W: run(contract, invoice, key)
    W->>W: ingest both documents, fingerprint
    W->>DB: read ledger by key (no write lock)
    alt stored result exists
        W-->>C: IDEMPOTENT_REPLAY or IDEMPOTENCY_CONFLICT (no provider call)
    else no stored result
        W->>P: extract and verify contract and invoice
        W->>W: business validation
        Note over W,P: all slow and external work is finished before any write
        W->>B: open transaction
        B->>DB: BEGIN IMMEDIATE (write lock, bounded wait)
        W->>DB: recheck ledger by key (inside the lock)
        alt another execution committed the key meanwhile
            W->>B: rollback, return replay or conflict
        else still free
            W->>DB: SAVEPOINT, classify, register invoice (A, B), store dedup result (C)
            W->>DB: route, store workflow result and events (D), store review item (E)
            alt outcome is a stored outcome
                W->>B: leave block cleanly
                B->>DB: fault point F, then COMMIT
                B-->>W: committed (fault point G may lose the response)
            else outcome is a failure or conflict
                W->>B: rollback (registration is undone too)
            end
        end
        W-->>C: result
    end
```

Order and rules:

1. Ingestion, the first idempotency read, provider calls, semantic verification and business validation happen **before** the transaction. **No network call happens while a write transaction is open** (PER-032 observes `in_transaction` at every provider call; it also shows the observer can fail).
2. `BEGIN IMMEDIATE` takes the write lock with a bounded wait.
3. **Recheck.** The workflow key is read again inside the lock. The first read was made without the lock and may be stale. If another execution committed the key in between, this execution rolls back and returns a replay or a conflict (PER-024, PER-025).
4. Duplicate classification reads the registry **in the same transaction**, so a different-key submission of the same invoice sees the winner's registration or is itself the winner, never both (PER-026).
5. Routing, the ledger commit and the review item are written under savepoints. A store call that fails rolls back to its savepoint; only the boundary decides whether everything commits.
6. A result that is not a stored outcome (a failure, a conflict, a replay) rolls the **whole** transaction back, including a registration made earlier in the same transaction.
7. A deferred foreign key that is still dangling at `COMMIT` makes the commit fail, and that is reported as a rollback.

The two circular references (invoice record to registering execution, execution to review item) are deferred foreign keys so the rows can be written in a natural order inside one transaction.

### 3. Outcome classes

| Class | Meaning | Persisted state | Result the caller gets | Safe to retry with the same key |
| --- | --- | --- | --- | --- |
| Not started | The write lock stayed busy past the timeout | nothing | `RETRYABLE_FAILURE`, `TRANSACTION_NOT_STARTED` | yes |
| Rolled back | A failure before `COMMIT` (fault points A to F, a commit failure) | nothing, from a fresh connection | `RETRYABLE_FAILURE`, `REGISTRY_FAILURE` or `TRANSACTION_ROLLED_BACK` (with `LEDGER_FAILURE` when the ledger write failed) | yes |
| Committed | `COMMIT` returned | everything | the normal result | n/a |
| Uncertain | The response was lost after `COMMIT` (fault point G), or a failed commit could not be confirmed rolled back | possibly everything | `RETRYABLE_FAILURE`, `COMMIT_OUTCOME_UNCERTAIN`, with no deduplication report attached | yes: a retry discovers the committed result as `IDEMPOTENT_REPLAY` |

After a rollback the service restores its in-memory stage records and event list from a snapshot taken before the transaction and records the deduplication stage as `FAILED` with the reason, so **a rolled-back registration is never reported as registered**. After an uncertain commit the result deliberately carries no deduplication report, because the response is not trusted to describe the rows.

`TRANSACTION_NOT_STARTED`, `TRANSACTION_ROLLED_BACK` and `COMMIT_OUTCOME_UNCERTAIN` are added to the retryable internal reason codes.

### 4. Fault points

| Point | Where | Tested outcome |
| --- | --- | --- |
| A `before_invoice_registration` | before the invoice insert | rolled back, 0 rows |
| B `after_invoice_registration` | after the invoice insert | rolled back, 0 rows |
| C `after_dedup_result` | after the dedup result insert | rolled back, 0 rows |
| D `after_workflow_result` | after the workflow result and events | rolled back, 0 rows |
| E `after_review_item` | after the review item | rolled back, 0 rows |
| F `before_commit` | immediately before `COMMIT` | rolled back, 0 rows |
| G `after_commit` | after `COMMIT`, before the caller sees the response | uncertain, all rows committed |

Fault points are named hooks (`FaultInjector`, default `NoFaults`). They are real raises at the real positions, verified by `reached[point] == 1`, and every check afterwards reads the file through a separate read-only connection with plain SQL. A, B and C surface as `REGISTRY_FAILURE` (the deduplication service maps a registry exception to `DEDUPLICATION_FAILED`); D and E as `TRANSACTION_ROLLED_BACK` with `LEDGER_FAILURE`; F as `TRANSACTION_ROLLED_BACK`.

PER-033 also kills a **real operating-system process** with `os._exit` at fault points B, E, F and G (no `finally`, no rollback call). After B, E and F the next process finds 0 rows and completes the key; after G it finds the committed rows and replays with zero provider calls. Points A, C and D were exercised in-process only.

### 5. Non-atomic mode still exists, and the difference is tested

With SQLite stores but **no** boundary, each store commits on its own: a failure after the workflow-result write leaves the invoice registered and no result (`FAILED_AFTER_REGISTRATION`, recovered by ADR-016's retry). A test asserts exactly that state, so the reason the boundary exists is demonstrated rather than asserted.

### 6. Business-exception policy

A verified invoice that violates the contract (a business exception) is still registered as "seen" in the same transaction as its result and review item, exactly as in memory (ADR-013). Registration is not acceptance. A conflicting duplicate registers nothing and creates one review item that points at the original record. No path creates a second review item for a replay or a retry.

### 7. Concurrency

- A barrier inside the provider makes every worker finish its first (lock-free) idempotency read before any worker writes, so the race is decided inside the write transaction rather than by timing.
- Four scenarios, four worker threads each with its own connection, three rounds each (the tests repeat; the file was also run six more times with no failure): same key and identical request, same key and different requests, different keys and the same invoice, different keys and different invoices. Each checks the result classification of every worker and the rows from an independent connection.
- Opening an up-to-date database takes no write lock (ADR-017), so workers opening connections do not contend with writers.
- A 1 ms busy timeout with 8 writers: each worker either finishes or returns a retryable failure; the file passes `integrity_check`, every stored execution has all nine of its events, and retrying the failed keys completes them without duplicate invoices (PER-034).

## What this does not do

- **It does not prevent concurrent provider calls.** Idempotency makes the stored *result* single; it does not reserve the key before the provider is called. The concurrency test observes that four workers sharing one key made all eight provider calls. A reservation mechanism would be a separate design.
- **Not exactly-once, not distributed.** One database file on one machine. Provider calls may recur on a retry. An "uncertain" outcome is resolved by retrying, not by knowing.
- **No extraction caching** and **no automatic key expiry.** Both are out of scope and not implemented.
- The in-memory mode keeps ADR-016's weaker, honestly documented guarantee.
- Fault injection shows the documented states for the injected faults. It does not enumerate every way SQLite or the disk can fail.

## Alternatives rejected

- **A saga or outbox for the persistent mode.** Unnecessary when both stores can share one SQLite transaction.
- **Holding the transaction open across provider calls.** It would serialize all writers behind network latency and make timeouts part of lock hold time.
- **Making the in-memory stores transactional too.** It would change tested behavior for no new capability.
- **Reporting an uncertain commit as success or as failure.** Either would be a guess. It is reported as uncertain and retried through idempotency.
