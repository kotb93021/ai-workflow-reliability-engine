# Atomic workflow finalization: making "registered but not recorded" impossible

Day 003 Task 001. All extraction results below are **simulated** by an offline scripted provider. They are not Gemini output. Everything shown was observed by running `scripts/offline_persistence_demo.py`, the test suite and the mutation experiments in this repository, on Windows 10 with CPython 3.12. The data is synthetic and the database is a single SQLite file on one machine.

## The problem

Day 002 left one honest gap. The invoice registry and the workflow ledger were two stores that committed independently. If a failure fell between them, an invoice could be registered ("seen") while the workflow result and its review item were never stored. The recovery was a retry that re-ran everything, including the provider calls, and relied on idempotent registration to avoid a second record. That worked, and it was documented as "not cross-store atomic".

Once state became durable the gap mattered more. A crash in that window now survives a restart: a registered invoice with no result and no review item, which a person would never be told about.

The design question was not "how do we add a database" but "what must be true after any single failure, and how do we show it from the outside".

## The design in one paragraph

Everything slow or external (reading the files, asking the provider, semantic verification, business rules) happens first, with no write lock held. Then one SQLite transaction does the rest: it takes the write lock, **reads the workflow key again** (the first read was lock-free and may be stale), classifies the invoice and registers it if new, routes, stores the workflow result with its ordered events, stores the review item, and commits once. The registry and the ledger share a single connection so that "one transaction" is literally true. A result that is not a stored outcome rolls the whole transaction back, including a registration made in it.

## Ten cases on a real database

The demo runs ten steps against a real SQLite file in a temporary directory, rebuilding the connection and every service between steps (a simulated restart). Row counts come from a separate read-only connection using plain SQL, not from the classes being exercised.

| # | Case | Outcome | Rows after (invoices, results, review items) | Provider calls |
| --- | --- | --- | --- | --- |
| 1 | Valid invoice, brand-new database | `READY_FOR_HUMAN_REVIEW` | (1, 1, 1) | 2 |
| 2 | Close everything, reopen, reload step 1 | stored result equals the original | (1, 1, 1) | 0 |
| 3 | Same file, new key, after the restart | `DUPLICATE_BLOCKED` | (1, 2, 1) | 2 |
| 4 | Step 1 key again, after the restart | `IDEMPOTENT_REPLAY` | (1, 2, 1) | **0** |
| 5 | Step 1 key, different invoice | `IDEMPOTENCY_CONFLICT` | (1, 2, 1) | **0** |
| 6 | Failure injected after the review item, before commit | `RETRYABLE_FAILURE` (`TRANSACTION_ROLLED_BACK`) | **(1, 2, 1) unchanged** | 2 |
| 7 | Retry of step 6, same key | `BUSINESS_EXCEPTION` | (2, 3, 2) | 2 |
| 8 | Failure injected after commit, before the caller sees it | `RETRYABLE_FAILURE` (`COMMIT_OUTCOME_UNCERTAIN`) | **(3, 4, 3) committed** | 2 |
| 9 | Retry of step 8, same key | `IDEMPOTENT_REPLAY` | (3, 4, 3) | **0** |
| 10 | Four concurrent submissions of one new invoice, four keys | one `BUSINESS_EXCEPTION`, three `DUPLICATE_BLOCKED` | (4, 8, 4) | 8 |

Then SQLite's own `integrity_check` returned `ok` and `foreign_key_check` found 0 violations, and the temporary directory was removed.

Steps 6 and 8 are the interesting pair. In both the caller sees the same kind of answer, a retryable failure, but the database says opposite things. After step 6 nothing at all was written, even though the invoice had already been registered inside the transaction. After step 8 everything was written, even though the caller was told something went wrong. Reporting step 8 as a plain failure would invite a second submission that looks fresh; reporting it as a success would be a guess. The system says what it knows, `COMMIT_OUTCOME_UNCERTAIN`, and lets idempotency resolve it: the retry in step 9 finds the committed result and replays it without calling the provider.

## Seven fault points, three outcome classes

| Point | Where | What the tests observed |
| --- | --- | --- |
| A `before_invoice_registration` | before the invoice insert | rolled back, 0 rows |
| B `after_invoice_registration` | after the invoice insert | rolled back, 0 rows |
| C `after_dedup_result` | after the invoice-level result | rolled back, 0 rows |
| D `after_workflow_result` | after the workflow result and events | rolled back, 0 rows |
| E `after_review_item` | after the review item | rolled back, 0 rows |
| F `before_commit` | immediately before `COMMIT` | rolled back, 0 rows |
| G `after_commit` | after `COMMIT` | **uncertain, all rows committed** |

For A to F the check is not "the code said it rolled back". A separate connection counts the rows in every table and finds zero, and the same key then succeeds on retry. A refused commit (a deferred foreign key left dangling) is classified the same way. For G the rows are committed and the retry replays them with no duplicate invoice, result or review item.

Two of the faults were also delivered as a **real process death**: the worker process calls `os._exit` at the fault point, with no `finally` and no rollback call. After deaths at B, E and F the next process finds an empty database that passes `integrity_check`, and completes the key. After a death at G it finds the committed rows and replays them.

## What the mutation experiments showed

Four deliberately wrong changes were applied one at a time to the final 829-test suite (the numbers below are from that run; an earlier run on 828 tests gave 10 failures for A and otherwise the same numbers), with the file restored byte-for-byte after each (SHA-256 verified) and the working tree checked afterwards.

| Mutation | What it does | Result |
| --- | --- | --- |
| A | Each store operation commits on its own inside the finalization transaction (the old two-store design) | 9 failed. The independent probe saw an invoice registered with **no workflow result** after faults D and E; after fault F everything was committed while the caller was told "rolled back". The finalization tests caught it. |
| B | The durable idempotency read always reports "not found" | 30 failed. The probe is the most instructive result: the replay still returned `IDEMPOTENT_REPLAY` and the rows were still correct, because the UNIQUE constraint, the first-writer-wins ledger commit and the invoice-level key caught it afterwards. **But the provider was called twice during the replay.** Only the call-count assertions exposed it. |
| C | Remove the UNIQUE constraint on the invoice identity (and separately on the content hash) | 1 failed in each case. The service still blocked the duplicate, because the deduplication service checks before inserting. Only the test that goes around the service and talks SQL to the database noticed. |
| D (extra) | Skip the in-transaction recheck of the workflow key | 3 failed. Final rows were still correct; the losers were classified by the invoice-level layer (`DEDUPLICATION_KEY_CONFLICT`) instead of the workflow-level one. The test that pins the workflow-level classification caught it. |

The pattern is the point. Each protection is redundant with another one, so removing one rarely breaks the visible result. That is good design and bad news for tests: a test that only looks at final rows would have passed B, C and D. The tests that failed were the ones that asserted *which layer* did the work (provider call count, the workflow-level reason code, a direct SQL insert).

Mutation C also exposed a weak test of mine. The first version of the registry-level uniqueness test passed under the mutation, because the clash record had no stored dedup result and the *deferred foreign key* refused it instead of the UNIQUE constraint. The test now stores a complete clash, so only the UNIQUE constraint can refuse it, and then it failed under the mutation as it should.

## Defects the tests found in my own implementation

These were found while writing the tests, not by review.

- **A busy database was reported as a permanent failure.** When the write lock could not be acquired, the exception escaped as an unexpected component error and the result was `PROCESSING_FAILED`, which is not retryable. A new `TransactionNotStartedError` now maps it to a retryable `TRANSACTION_NOT_STARTED` with nothing written.
- **Opening an up-to-date database took the write lock.** The migration check always began with `BEGIN IMMEDIATE`, so opening a connection contended with writers. It now verifies in a read transaction and takes the write lock only if a migration is pending.
- **A money value in exponent form loaded successfully.** `1.25E+3` is a valid `Decimal`. The loader now accepts only canonical plain-digit text and the writer refuses anything else.
- **A wrong premise about SQLite.** I assumed `CHECK (typeof(total_amount) = 'text')` rejects a float. SQLite's TEXT affinity turns a bound float into text before the check runs, so it does not. The check only blocks `NULL` and `BLOB`; the real protection is that the serializer binds `str(Decimal)`. The test and the documentation now say so.

## What it does not do

- It does **not** prevent concurrent provider calls. With four workers sharing one key, all eight provider calls happened; only one result was stored. Idempotency made the result single; it did not reserve the key before the provider was called.
- It is **not exactly-once** and **not distributed**: one SQLite file on one machine. A retry can repeat provider calls.
- It tested **four threads** and sequential processes, not many processes, other hosts, a network filesystem, power loss or a full disk.
- Idempotency keys are kept **forever**; there is no expiry. Extraction is **not cached**.
- Evidence quotes from the synthetic documents are stored in plain text. This is **not a privacy-safe production store**: no encryption, no access control, no backup.
- Registering an invoice still means "seen", never approved. Every stored row has `financial_approval = 0` and `payment_action = 0`, enforced by a `CHECK`, and there is no payment capability.
- `ruff` and `mypy` were **not run**; neither is installed here.
- No live Gemini call was made for any of this.

## The takeaway

Atomicity was not hard to implement once both stores shared a connection. What took work was showing it from the outside: counting rows from a separate connection after each injected fault, killing a real process, and then breaking the implementation on purpose to learn which tests notice, and which only look like they do.
