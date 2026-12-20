# ADR-020: Human review state management

- Status: Accepted (local, unauthenticated demo API; recommendations only)
- Date: 2026-12-20
- Task: Day 003 Task 002
- Requirements: REQ-045, REQ-046
- Related: ADR-004, ADR-015, ADR-017, ADR-018, ADR-019

## Context

Since Day 002 Task 003 the workflow creates a review item for every outcome that needs a person (`READY_FOR_HUMAN_REVIEW`, `SOURCE_VERIFICATION_REQUIRED`, `BUSINESS_EXCEPTION`, `DUPLICATE_CONFLICT`). Until now nothing could read or resolve one. A person must be able to say "I have seen this", "this needs correcting" or "this case is closed" without the system ever turning that into an approval, and two people acting on the same case must not silently overwrite each other.

## Decision

### 1. What a review decision is, and is not

A decision is a **case-management event**: it records that a person acknowledged, asked for a correction of, or closed a case. It is **not** a financial approval, authorizes no payment, and does not change the workflow result, the invoice records or the stored `financial_approval` / `payment_action` values (both remain 0 and the database refuses anything else). API-044 compares every version 1 table byte for byte before and after decisions.

### 2. States and transitions

```mermaid
stateDiagram-v2
    [*] --> OPEN: review item created (version 1)
    OPEN --> ACKNOWLEDGED: ACKNOWLEDGE
    OPEN --> CORRECTION_REQUESTED: REQUEST_CORRECTION
    OPEN --> CLOSED: CLOSE_CASE
    ACKNOWLEDGED --> CORRECTION_REQUESTED: REQUEST_CORRECTION
    ACKNOWLEDGED --> CLOSED: CLOSE_CASE
    CORRECTION_REQUESTED --> ACKNOWLEDGED: ACKNOWLEDGE
    CORRECTION_REQUESTED --> CLOSED: CLOSE_CASE
    CLOSED --> [*]
```

`CLOSED` is terminal. `ACKNOWLEDGE` from `ACKNOWLEDGED` and `REQUEST_CORRECTION` from `CORRECTION_REQUESTED` are not allowed: a decision always changes the state, so the history never contains a no-op. The table lives in `awre.reviews.models` (pure Python, no storage, no clock) and is the only definition of the transitions.

### 3. Optimistic concurrency

Every review item has a `version`, starting at 1 and increasing by 1 with each recorded decision. `POST /api/v1/reviews/{id}/decision` requires `expected_version` (a strict integer; `"1"`, `1.0` and `true` are refused rather than coerced). The check order is fixed: unknown item (404), stale version (409 `REVIEW_VERSION_CONFLICT`), invalid transition (409 `REVIEW_TRANSITION_INVALID`). A stale version is reported first because it means the caller is looking at an out-of-date case, and its other assumptions cannot be trusted. The 409 body carries `current_version` and `current_state` so the caller can re-read and decide again.

The version check is made against the row read **inside** the write transaction (`BEGIN IMMEDIATE`), so two concurrent decisions serialize on SQLite's write lock: exactly one is recorded and the rest see a stale version (API-035: six threads, one 200, five 409).

Three layers protect this, and mutation experiment B measured which ones the tests actually exercise:

1. the pure check in `plan_decision` (removing it failed 5 unit and integration tests plus the demo test);
2. the `UPDATE ... WHERE review_item_id = ? AND version = ?` row-count guard in the store (**not independently exercised**: with the pure check present it cannot fire under the write lock, so removing it changed no test result);
3. `UNIQUE (review_item_id, version)` on the decision table (a last line of defence; no test inserts a duplicate version directly).

Layers 2 and 3 are defence in depth against a future change that moves the read outside the lock. They are documented as redundant, not as tested.

### 4. Persistence (schema version 2)

A **new** migration, version 2; version 1 and its published checksum are untouched (REV-009 pins the literal `adc2db13...6b88`; the version 2 checksum is `17d80a68...614d`).

| Object | Purpose |
| --- | --- |
| `review_states` | One row per review item: `state`, `version`, `updated_at`. This is the only mutable review row. |
| `review_decisions` | Append-only events: `decision_id`, `review_item_id`, `version` (>= 2), `disposition`, `previous_state`, `new_state`, optional `reviewer_note` (1 to 500 characters), `decided_at`, fixed `actor`, `financial_approval = 0`, `payment_action = 0`. `UNIQUE (review_item_id, version)`, `CHECK (previous_state <> new_state)`. |
| `review_decisions_no_update`, `review_decisions_no_delete` | Triggers: the database refuses to change or remove history. |
| `review_items_initial_state` | `AFTER INSERT` trigger on `review_items`: a new item gets `OPEN`, version 1 in the **same transaction** as the item, so the existing ledger code needed no change and a rolled-back finalization rolls the state row back with it. |
| back-fill | Existing review items become `OPEN` at version 1 during the migration. |

`review_items` (the original recommendation, its evidence and its flags) is never updated. The decision, the new state and the new version are written in one transaction; a fault injected between the decision insert and the state update (fault points `AFTER_REVIEW_DECISION_INSERT`, `AFTER_REVIEW_STATE_UPDATE`) rolls both back (API-036 at store and HTTP level).

An existing version 1 database upgrades in place on first start. REV-010 and API-038 build a version 1 database with the real workflow code, upgrade it, and compare every version 1 row before and after.

### 5. Actor

The only actor value is `UNAUTHENTICATED_LOCAL_REQUEST`, enforced by a CHECK constraint. The API rejects a `reviewer` field (the request model forbids extra fields). Recording a name the system cannot verify would be a claim without evidence; real identities need authentication, which does not exist.

### 6. Notes

A note is optional, 1 to 500 characters, and may not contain control characters or be blank. It is stored as text and returned as JSON; it is not interpreted, rendered or executed. Notes are untrusted input like every other document-derived value.

## Consequences

- The review queue and history are durable and survive a restart (API-037).
- A caller that loses a race must re-read and decide again; there is no automatic merge.
- `updated_at` and `decided_at` are generated by the server clock in UTC with millisecond precision. Version 1 rows have no timestamps, so lists use creation (rowid) order, not time.
- There is no assignment, no SLA, no notification and no per-reviewer permission. `CLOSE_CASE` does not mean the invoice was approved or paid, and nothing in AWRE acts on it.
