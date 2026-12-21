# AWRE architecture overview

Status: Day 005 Task 003.

This document describes the intended processing pipeline and separates planned components from components that exist in the repository today. Release diagrams for the two entry paths, workflow decisions, and atomic persistence are in [`docs/architecture/diagrams.md`](diagrams.md).

## Pipeline

```mermaid
flowchart LR
    A[Document Ingestion] --> B[LLM Extraction]
    B --> C[Structured Output Validation]
    C --> D[Independent Evidence Verification]
    D --> E[Business Rules]
    D --> DD[Duplicate Detection and Idempotency]
    E --> F[Workflow Orchestration]
    DD --> F
    F --> G[Human Review]
    F --> H[Audit Trail]
    G --> H
```

## Component status

| Stage | Intended responsibility | Day 004 Task 001 status |
| --- | --- | --- |
| Document Ingestion | Accept supported synthetic documents, preserve identity, extract readable text | **IMPLEMENTED, OFFLINE VERIFIED** for local UTF-8 TXT and text-based PDF files. |
| LLM Extraction | Map source text to structured fields through a provider-independent interface | **IMPLEMENTED.** Default execution is mock. Day 004 Task 003 observed live Gemini extraction on two synthetic n8n workflows. That sample is not general accuracy. |
| Structured Output Validation | Validate extracted payloads against typed schemas | **IMPLEMENTED, OFFLINE VERIFIED.** |
| Independent Evidence Verification | Check claimed fields against source evidence | **IMPLEMENTED, OFFLINE VERIFIED** for documented labeled synthetic layouts. |
| Foundation orchestration | Connect ingestion through verification and return a foundation outcome | **IMPLEMENTED, OFFLINE VERIFIED.** |
| Business Rules | Flag duplicates, inconsistencies, and policy violations | **PARTIALLY IMPLEMENTED, OFFLINE VERIFIED.** `awre.business` implements a verified input gate and demonstration policy `business-policy-v1` (RULE-001 to RULE-005: contract reference, vendor, currency, exact amount, required information) for one contract and one invoice. Taxes, installments, partial payments, and amendments are **NOT IMPLEMENTED.** See ADR-012. |
| Duplicate Detection and Idempotency | Detect repeated files and repeated business invoices, and make repeated requests safe | **IMPLEMENTED, OFFLINE VERIFIED.** `awre.deduplication` implements policy `dedup-policy-v1`: exact-file duplicates by content SHA-256, business identity from independently verified vendor and invoice ID, conflicting-duplicate detection, idempotency keys, replay, and key conflicts, over an injectable registry. The in-memory registry is the default; `awre.persistence` provides a durable SQLite registry with the same behavior (Day 003 Task 001). Distributed idempotency, fuzzy vendor matching, and corrected-invoice supersession are **NOT IMPLEMENTED.** See ADR-013, ADR-014 and ADR-017. |
| Workflow Orchestration | Sequence the stages for one contract and one invoice, route outcomes, make requests idempotent | **IMPLEMENTED AS A DEMONSTRATION POLICY, OFFLINE VERIFIED.** `awre.workflows` implements an explicit state machine, routing policy `workflow-policy-v1`, 15 exception categories with a retry disposition, a workflow-level idempotency ledger, and structured results with execution evidence. In memory by default; with an optional storage-neutral finalization boundary and the SQLite stores, the registration, results, events and review item commit in one transaction (ADR-018). No automatic retry, no distributed idempotency, no n8n, no web framework. See ADR-015, ADR-016 and ADR-018. |
| Persistence | Keep registry, workflow results, events and review items across restarts | **IMPLEMENTED, OFFLINE VERIFIED, OPTIONAL.** `awre.persistence` (standard-library `sqlite3`, schema v3 with checksummed migrations 1 to 3, one file on one machine). Version 3 adds extraction provenance. Historical rows without provenance stay `NOT_RECORDED`. Synthetic data only; **not** a privacy-safe production store, not distributed, no backup, no key expiry. See ADR-017. |
| Human Review | Require a person to resolve uncertain or failed results | **IMPLEMENTED AS CASE MANAGEMENT, OFFLINE VERIFIED.** The workflow creates review items (a recommendation, never an approval). Through the local API a person can list the queue and record `ACKNOWLEDGE`, `REQUEST_CORRECTION` or `CLOSE_CASE` decisions with optimistic version checking and an append-only history (`awre.reviews`, schema v2; ADR-020). Day 005 Task 001 adds a local review-center page on the dashboard. A decision is **not** a financial approval. Assignment, notification and reviewer identity are **NOT IMPLEMENTED.** |
| Audit Trail | Persist execution evidence | **Partial.** Ordered execution events are persisted per stored workflow result when the SQLite stores are used. Failures and replays are not stored; there is no audit query interface, no tamper evidence and no retention policy. |
| HTTP API | Expose submission, history, invoices, review queue and counts locally | **IMPLEMENTED, LOCAL ONLY.** `awre.api` (FastAPI, `python -m awre.api`, 127.0.0.1, no authentication). Default mode remains the offline simulated provider. Day 004 Task 003 exercised live Gemini through an isolated API process. See ADR-019 and ADR-027. |
| External automation | Receive documents outside AWRE and act on the API result without becoming a second decision engine | **IMPLEMENTED, LOCAL ONLY.** The workflow in `integrations/n8n` forwards both documents and the caller's `Idempotency-Key` to the fixed loopback API and routes the reply. Day 004 Task 003 submitted two live synthetic pairs through an isolated n8n webhook. The webhook remains unauthenticated. See ADR-021, ADR-022, ADR-023, ADR-024 and ADR-027. |
| Dashboard | Present the existing local API as an operations interface | **IMPLEMENTED, LOCAL ONLY.** `/dashboard` is a same-origin HTML/CSS/JavaScript client of the existing API (ADR-028). It does not add business rules, authentication, approval or payment. Dashboard submissions call FastAPI directly. |
| Product demonstration | Make the local product installable, startable and inspectable | **IMPLEMENTED, LOCAL ONLY.** Day 005 Task 002 adds repeated-start launcher behavior, a dashboard-only start, and an isolated simulated demo on separate loopback ports. The demo database is not the owner database. |
| Production authentication, extraction caching, key expiry, payment | Not yet scoped | **NOT IMPLEMENTED.** |

## Foundation outcomes

- `INGESTION_FAILED`
- `PROVIDER_FAILED`
- `RESPONSE_VALIDATION_FAILED`
- `EXTRACTION_INCOMPLETE`
- `VERIFICATION_FAILED`
- `REVIEW_REQUIRED`
- `VERIFIED_WITHIN_SUPPORTED_SCOPE`

A verified foundation outcome is not financial approval.

## Business validation

`BusinessValidationService.validate(contract_result, invoice_result)` consumes two `PipelineResult` objects from `FoundationPipeline`. It does not parse documents, call providers, or repeat semantic verification, and it imports no provider SDK, parsing, storage, dashboard, or workflow code.

```mermaid
flowchart LR
    P1[Contract PipelineResult] --> G[Verified input gate]
    P2[Invoice PipelineResult] --> G
    G -->|structural finding| V[VALIDATION_FAILED]
    G -->|source verification finding| S[SOURCE_VERIFICATION_REQUIRED]
    G -->|all required fields VERIFIED| R[RULE-001 to RULE-005]
    R -->|all pass| OK[BUSINESS_RULES_PASSED]
    R -->|any fail| X[BUSINESS_EXCEPTION]
```

When the gate fails, all rules are reported as `BLOCKED`. `BUSINESS_RULES_PASSED` allows the invoice to continue through the workflow. It is not financial approval: `financial_approval` and `payment_action` are typed `Literal[False]`. Reports are in memory only.

### Business outcomes

- `BUSINESS_RULES_PASSED`
- `BUSINESS_EXCEPTION`
- `SOURCE_VERIFICATION_REQUIRED`
- `VALIDATION_FAILED`

## Duplicate detection and idempotency

`DeduplicationService(registry).process(invoice_result, idempotency_key)` consumes one invoice `PipelineResult` and reuses the business verified-input gate, so a business identity is derived only from independently verified values. It does not parse documents or call providers.

```mermaid
flowchart TD
    K[Idempotency key and invoice result] --> L{Key already stored?}
    L -->|same request fingerprint| RP[Replay stored result]
    L -->|different fingerprint| IC[IDEMPOTENCY_CONFLICT]
    L -->|no| VG{Verified identity fields?}
    VG -->|no| VR[VERIFICATION_REQUIRED]
    VG -->|yes| H{Content hash registered?}
    H -->|yes| EX[EXACT_FILE_DUPLICATE or CONFLICTING_DUPLICATE]
    H -->|no| ID{Identity registered?}
    ID -->|compared values equal| BD[BUSINESS_DUPLICATE]
    ID -->|a compared value differs| CD[CONFLICTING_DUPLICATE]
    ID -->|no| NEW[NEW_INVOICE: register atomically]
```

Check, register and key storage happen in one registry transaction. A registry failure gives `DEDUPLICATION_FAILED`, leaves no partial state, and does not consume the key. `NEW_INVOICE` is the only classification that registers a record, and registration means "seen", not approved. `financial_approval` and `payment_action` are typed `Literal[False]`. The only registry is in memory and process-local.

### Duplicate classifications

- `NEW_INVOICE`
- `EXACT_FILE_DUPLICATE`
- `BUSINESS_DUPLICATE`
- `CONFLICTING_DUPLICATE`
- `VERIFICATION_REQUIRED`
- `IDEMPOTENCY_CONFLICT`
- `DEDUPLICATION_FAILED`

## Workflow orchestration and exception routing

`WorkflowService(pipeline, business, deduplication, ledger).run(contract_path, invoice_path, idempotency_key)` runs the three existing components in order and routes their outcomes with a pure function. It duplicates no component logic and imports no provider SDK, web framework, database client or n8n.

```mermaid
flowchart TD
    IN[Contract, invoice, idempotency key] --> ID[Identify both documents locally]
    ID -->|ingestion failure| PF[PROCESSING_FAILED]
    ID --> FP[Workflow request fingerprint]
    FP --> LG{Key in ledger?}
    LG -->|same fingerprint| RP[IDEMPOTENT_REPLAY: no provider call]
    LG -->|different fingerprint| IC[IDEMPOTENCY_CONFLICT: no provider call]
    LG -->|no| EX[Extraction and source verification per document]
    EX -->|provider failure, all retryable| RF[RETRYABLE_FAILURE]
    EX -->|other provider failure| PF
    EX --> BV[Business validation]
    BV -->|verification required| SV[SOURCE_VERIFICATION_REQUIRED: no registration]
    BV -->|structural failure| PF
    BV -->|passed or exception| DD[Duplicate classification and registration]
    DD -->|registry failure| RF
    DD -->|exact or business duplicate| DB[DUPLICATE_BLOCKED: no review item]
    DD -->|conflicting duplicate| DC[DUPLICATE_CONFLICT: review item]
    DD -->|new, business exception| BE[BUSINESS_EXCEPTION: review item]
    DD -->|new, rules passed| RD[READY_FOR_HUMAN_REVIEW: review item]
```

The state machine (`RECEIVED`, `INGESTION_COMPLETED`, `EXTRACTION_COMPLETED`, `SOURCE_VERIFICATION_COMPLETED`, `BUSINESS_VALIDATION_COMPLETED`, `DEDUPLICATION_COMPLETED`, `ROUTED`) allows each state to move to the next, or directly to `ROUTED`. Anything else raises `InvalidTransitionError`. The exact table, the 14-row routing precedence and the retry dispositions are in ADR-015. Idempotency, the ledger and the recovery path are in ADR-016.

### Workflow outcomes

- `READY_FOR_HUMAN_REVIEW`
- `SOURCE_VERIFICATION_REQUIRED`
- `BUSINESS_EXCEPTION`
- `DUPLICATE_BLOCKED`
- `DUPLICATE_CONFLICT`
- `IDEMPOTENCY_CONFLICT`
- `IDEMPOTENT_REPLAY`
- `RETRYABLE_FAILURE`
- `PROCESSING_FAILED`

`READY_FOR_HUMAN_REVIEW` is a recommendation to a person, not an approval. The workflow retries nothing by itself: `retry_eligible` states whether a caller may retry safely. The result carries execution evidence (ordered events with stage, states, outcome, reason codes and elapsed time) and never carries document text or confidence scores.

## Persistence and atomic finalization

Durable storage is optional and isolated. `awre.persistence` depends on the domain packages; the domain, routing and workflow packages do not depend on it and do not import `sqlite3` (checked by test PER-040).

```mermaid
flowchart LR
    WS[WorkflowService] -->|optional| FB[FinalizationBoundary interface]
    WS --> DS[DeduplicationService]
    DS --> RI[DeduplicationRegistry interface]
    WS --> LI[WorkflowLedger interface]
    RI -.-> MR[InMemoryRegistry]
    LI -.-> ML[InMemoryWorkflowLedger]
    RI -.-> SR[SqliteRegistry]
    LI -.-> SL[SqliteWorkflowLedger]
    FB -.-> SB[SqliteFinalizationBoundary]
    SR --> SS[SqliteSession: one connection]
    SL --> SS
    SB --> SS
    SS --> DB[(SQLite file, WAL)]
```

Dotted arrows are implementations of an interface. The three SQLite classes built by `open_stores()` share one `SqliteSession`, which is what lets one transaction cover all of the workflow's writes. The entity-relationship diagram, constraints, connection settings and migration policy are in ADR-017; the transaction sequence diagram, the seven fault points and the outcome classes are in ADR-018.

### In-memory and persistent modes

| | In-memory (default) | SQLite without a boundary | SQLite with the finalization boundary |
| --- | --- | --- | --- |
| Survives a restart | no | yes | yes |
| Registry and ledger commit together | no (separate locks) | no (separate commits) | **yes, one transaction** |
| A failure between registry and ledger | invoice registered, no result; recovered by retry (ADR-016) | same | nothing persisted (fault points A to F); retry runs as a first execution |
| Lost response after commit | not applicable | not applicable | `COMMIT_OUTCOME_UNCERTAIN`; retry replays the committed result |
| Workflow key rechecked under the write lock | no | no | **yes** |
| Tested concurrency | 12 threads | not separately tested | 4 threads with separate connections, 4 scenarios |
| Provider calls can recur on a retry | yes | yes | yes |
| Concurrent identical requests may each call the provider | yes | yes | **yes** (not prevented) |

No mode is exactly-once or distributed.

## HTTP API and review management

```mermaid
flowchart TB
    Client[HTTP client] --> Uvicorn[Uvicorn on 127.0.0.1]
    Uvicorn --> Limit[BodyLimitMiddleware]
    Limit --> Routers[Routers: health, workflows, invoices, reviews, metrics]
    Routers --> Uploads[uploads: type from bytes, generated names, temp dir]
    Routers --> Mapping[outcomes + errors: stable codes, fail closed]
    Routers -->|run_in_threadpool| Worker[Worker thread]
    Worker --> Stores[PersistentStores: one per request, same thread]
    Stores --> Service[WorkflowService]
    Stores --> Reviews[SqliteReviewStore]
    Stores --> Reads[SqliteReadRepository]
    Service --> Provider[Provider]
    Stores --> DB[(SQLite file, schema v3)]
```

Layering rules, each checked by a test (API-047):

- `awre.api` is the only package that imports FastAPI and the only one that knows HTTP. It contains no SQL.
- `awre.workflows`, `awre.business`, `awre.deduplication`, `awre.persistence`, `awre.reviews` and the rest of the engine do not import FastAPI.
- `awre.reviews` is pure (states, transitions, version rule, note validation). `awre.persistence.reviews` stores decisions; `awre.persistence.reads` provides read-only queries and counts.
- The provider is chosen by trusted server configuration (`ApiSettings`) when the application is created, never by a request. The offline provider (`awre.extraction.providers.offline_demo`) is a labeled closed catalog, not a model.
- Settings reach the ingestion layer through a context-local override, so the offline API never reads `.env`.

Review item lifecycle (ADR-020): `OPEN` (version 1) can become `ACKNOWLEDGED`, `CORRECTION_REQUESTED` or `CLOSED`; `ACKNOWLEDGED` and `CORRECTION_REQUESTED` can move to each other or to `CLOSED`; `CLOSED` is terminal. Each decision is appended to `review_decisions`, which the database refuses to update or delete.

Known limits: no authentication, no TLS, no rate limiting; a decision records the fixed actor `UNAUTHENTICATED_LOCAL_REQUEST`; persisted `source_filename` is the generated name; metrics are counts only.

## External automation

```mermaid
flowchart LR
    Caller[Local caller] --> Hook[n8n webhook 127.0.0.1:5678]
    Hook --> Gate[Request structure check]
    Gate -->|invalid| Reply[Automation response]
    Gate -->|valid| API[AWRE POST /api/v1/workflows]
    API --> Check[Reply structure check]
    Check --> Branch[Named outcome branch]
    Branch --> Reply
```

The exported workflow is `integrations/n8n/workflows/awre-document-processing.json`. The destination URL is a literal. The workflow fails closed on an unknown outcome or a success whose approval flags are not exactly false. A retry, when one is safe, is the caller's job and must reuse the same key and the same bytes. Details are in `integrations/n8n/README.md`.

## Trust boundaries

- Documents and model output are untrusted data.
- Schema validity is not factual accuracy.
- Evidence existence is not field support.
- Provider failure must not become success.
- Business rules run only on evidence-verified fields. An extraction error is never reported as a vendor discrepancy.
- Only independently verified vendor and invoice ID form a business identity; an AI claim alone never registers one.
- The workflow fails closed: an unrecognized or missing component outcome is `PROCESSING_FAILED`, never `READY_FOR_HUMAN_REVIEW`.
- Stored rows cannot claim an approval or a payment: `financial_approval` and `payment_action` are `CHECK = 0` in the database as well as `Literal[False]` in the types.
- Stored data is validated when loaded. A malformed or inconsistent row is an error, never a replay.
- Live Gemini execution is opt-in. Day 001 ran one smoke test. Day 004 Task 003 ran one bounded n8n end-to-end experiment. Normal defaults remain offline.
- The server's current provider mode is not historical execution evidence. Stored workflows keep the provenance captured when they ran. A record written before provenance support is returned as `NOT_RECORDED`.
- Updating the isolated n8n workflow does not delete the local n8n data directory. A confirmed oversized upload is a non-retryable rejection, not a retryable backend outage.
- The HTTP status never carries the business decision: a 200 can hold a business exception; an unknown outcome is a 500.
- File names and review notes from a client are untrusted display text. They never become paths and are never interpreted.
- A review decision is a recorded case event. It cannot approve or pay, and the database enforces both flags as 0.
- The n8n workflow is not a second decision engine. An unknown backend outcome fails closed and is not reported as ready for human review.
- Secrets stay out of version control.
- Quality gates (Ruff, Mypy, coverage, Bandit, pip-audit) and the offline benchmark measure engineering evidence. They do not prove factual accuracy or production security.
- Operational workflow logs record execution id, outcome, reason code, duration, retry eligibility and provider mode. They do not record document text.
