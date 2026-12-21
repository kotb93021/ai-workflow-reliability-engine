# AWRE architecture diagrams

Status: Day 005 Task 003. These diagrams describe implemented behavior only. They do not show production authentication, payment, public deployment, or distributed exactly-once execution.

## Diagram A — System architecture

Two actual entry paths share one engine. Dashboard submissions call FastAPI directly. External callers use the n8n webhook, which forwards the documents and the `Idempotency-Key` to FastAPI.

```mermaid
flowchart TB
    Dash[Dashboard /dashboard]
    Ext[External caller]
    N8N[n8n webhook]
    API[FastAPI loopback API]
    subgraph Engine[AWRE engine]
        Ingest[Document ingestion]
        ProvAbs[Provider abstraction]
        Sim[offline-demo-simulated]
        Gem[Gemini provider]
        Schema[Structured extraction validation]
        Verify[Independent source verification]
        Biz[Business validation]
        Dedup[Duplicate detection]
        Orch[Workflow orchestration]
        Persist[Atomic persistence]
        Review[Human review]
        Prov[Execution provenance]
    end
    DB[(SQLite schema v3)]

    Dash --> API
    Ext --> N8N --> API
    API --> Orch
    Orch --> Ingest
    Ingest --> ProvAbs
    ProvAbs --> Sim
    ProvAbs --> Gem
    Sim --> Schema
    Gem --> Schema
    Schema --> Verify
    Verify --> Biz
    Verify --> Dedup
    Biz --> Orch
    Dedup --> Orch
    Orch --> Persist
    Persist --> DB
    Persist --> Review
    Persist --> Prov
```

Default execution uses `offline-demo-simulated`. Gemini is used only when the server is started in live mode. The dashboard is a same-origin client of the existing API. It is not a second decision engine.

## Diagram B — Workflow decision flow

Idempotent replay and workflow-key conflicts are decided from the ledger before components run. Every other stored routing outcome is chosen by `routing.decide` under `workflow-policy-v1`. The first matching rule wins. There is no default branch that routes to `READY_FOR_HUMAN_REVIEW`.

```mermaid
flowchart TD
    Start[Submission with Idempotency-Key]
    Ledger{Stored key?}
    Replay[IDEMPOTENT_REPLAY]
    KeyConflict[IDEMPOTENCY_CONFLICT]
    Extract{Extraction or verification failed?}
    SourceReq[SOURCE_VERIFICATION_REQUIRED]
    ProcFail[PROCESSING_FAILED]
    Retry[RETRYABLE_FAILURE]
    Dedup{Duplicate classification}
    DupBlock[DUPLICATE_BLOCKED]
    DupConflict[DUPLICATE_CONFLICT]
    Biz{Business rules}
    BizEx[BUSINESS_EXCEPTION]
    Ready[READY_FOR_HUMAN_REVIEW]
    Human[Human review item]

    Start --> Ledger
    Ledger -->|same request| Replay
    Ledger -->|different request| KeyConflict
    Ledger -->|new key| Extract
    Extract -->|AI claim not independently verified| SourceReq
    Extract -->|retryable provider or registry failure| Retry
    Extract -->|unrecoverable or fail-closed error| ProcFail
    Extract -->|verified| Dedup
    Dedup -->|exact-file or business duplicate| DupBlock
    Dedup -->|same identity, conflicting verified data| DupConflict
    Dedup -->|new invoice| Biz
    Biz -->|genuine discrepancy| BizEx
    Biz -->|rules passed| Ready
    SourceReq --> Human
    DupConflict --> Human
    BizEx --> Human
    Ready --> Human
```

`SOURCE_VERIFICATION_REQUIRED` is an extraction or evidence problem. `BUSINESS_EXCEPTION` is a verified invoice that disagrees with the verified contract. A valid invoice still requires human review. Replay returns the stored result and creates no second invoice or review row. `RETRYABLE_FAILURE` is an operational failure; the caller may retry with the same key. None of these outcomes approve or pay.

## Diagram C — Atomic persistence and replay

A new stored terminal execution commits related rows in one SQLite transaction. A same-key replay reads the original stored result.

```mermaid
flowchart LR
    Exec[Workflow execution]
    Reg[Invoice registry]
    DedupEv[Deduplication evidence]
    Review[Review item]
    Events[Ordered events]
    Prov[Extraction provenance]
    Txn[One SQLite transaction]
    Replay[Same-key replay]

    Exec --> Txn
    Reg --> Txn
    DedupEv --> Txn
    Review --> Txn
    Events --> Txn
    Prov --> Txn
    Txn -->|commit together or roll back together| Stored[Stored terminal result]
    Replay -->|no second registration, review or generation| Stored
```

The finalization boundary rechecks the workflow idempotency key and the duplicate identity inside the transaction. No provider or network call occurs inside it. A rolled-back failure leaves no partial registration. A replay returns the original provenance and does not rewrite it because the current server mode changed.

## Review-state diagram

This existing review machine remains case bookkeeping. It is not an approval workflow.

```mermaid
stateDiagram-v2
    [*] --> OPEN
    OPEN --> ACKNOWLEDGED: ACKNOWLEDGE
    OPEN --> CORRECTION_REQUESTED: REQUEST_CORRECTION
    OPEN --> CLOSED: CLOSE_CASE
    ACKNOWLEDGED --> CORRECTION_REQUESTED: REQUEST_CORRECTION
    ACKNOWLEDGED --> CLOSED: CLOSE_CASE
    CORRECTION_REQUESTED --> ACKNOWLEDGED: ACKNOWLEDGE
    CORRECTION_REQUESTED --> CLOSED: CLOSE_CASE
```
