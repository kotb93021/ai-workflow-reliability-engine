# AWRE architecture overview

Status: Day 001 Task 001.

This document describes the intended processing pipeline and separates planned components from components that exist in the repository today.

## Pipeline

```mermaid
flowchart LR
    A[Document Ingestion] --> B[LLM Extraction]
    B --> C[Structured Output Validation]
    C --> D[Independent Evidence Verification]
    D --> E[Business Rules]
    E --> F[Workflow Orchestration]
    F --> G[Human Review]
    F --> H[Audit Trail]
    G --> H
```

## Component status

| Stage | Intended responsibility | Day 001 Task 001 status |
| --- | --- | --- |
| Document Ingestion | Accept supported synthetic documents, read source bytes, preserve identity | **Planned.** Package `src/awre/ingestion/` exists as a placeholder. Sample documents exist under `samples/`. |
| LLM Extraction | Map source text to structured fields through a provider-independent interface | **Planned.** Package `src/awre/extraction/` exists as a placeholder. No provider client is implemented. No live API calls are made. |
| Structured Output Validation | Validate extracted payloads against typed schemas | **Partially implemented.** Pydantic schemas exist in `src/awre/schemas/`. A full validation service is not implemented. |
| Independent Evidence Verification | Check amounts, currencies, vendors, and contract references against source evidence | **Planned.** Independent expected values exist for fixtures. No verification runtime is implemented. |
| Business Rules | Flag duplicates, inconsistencies, and policy violations | **Planned.** Package `src/awre/validation/` is a placeholder. |
| Workflow Orchestration | Sequence stages, handle failures, and route review cases | **Planned.** Package `src/awre/workflows/` is a placeholder. |
| Human Review | Require a person to resolve uncertain, conflicting, or failed results | **Planned.** Status schema can represent `needs_review`. No review interface is implemented. |
| Audit Trail | Record traceable execution evidence for every run | **Planned.** Package `src/awre/persistence/` is a placeholder. `ProcessingStatus.run_id` exists as a schema field. |

## Implemented in Day 001 Task 001

- Repository layout and packaging
- Requirements, architecture, and ADRs
- Typed schemas for document metadata, evidence references, contract extraction, invoice extraction, extraction results, and processing status
- Explicit missing/uncertain field representation
- Deterministic synthetic fixtures and independent expected values
- Unit tests for schemas, fixtures, configuration redaction, and repository safety

## Not implemented

- PDF or binary ingestion
- LLM calls or extraction adapters
- Evidence verification engine
- Business-rule engine
- Workflow runtime
- Human-review application
- Persistent audit store
- Payment or approval actions

## Trust boundaries

- Documents are untrusted data.
- Schema validity is not factual accuracy.
- External service failure must not become success.
- Secrets stay out of version control.
- Financial transactions are out of scope for autonomous action.
