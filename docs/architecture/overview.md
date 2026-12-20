# AWRE architecture overview

Status: Day 001 Task 004.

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

| Stage | Intended responsibility | Day 001 Task 004 status |
| --- | --- | --- |
| Document Ingestion | Accept supported synthetic documents, read source bytes, preserve identity, extract readable text | **Implemented** for local UTF-8 TXT and text-based PDF files. |
| LLM Extraction | Map source text to structured fields through a provider-independent interface | **Implemented offline.** Mock provider and Gemini adapter exist. Default execution is mock. Live Gemini verification is pending. |
| Structured Output Validation | Validate extracted payloads against typed schemas | **Implemented** for extraction response parsing and domain schema conversion. |
| Independent Evidence Verification | Check amounts, currencies, vendors, and contract references against source evidence | **Implemented** for documented labeled synthetic layouts. Evidence existence and field support are checked independently of the provider. |
| Business Rules | Flag duplicates, inconsistencies, and policy violations | **Planned.** Cross-document invoice-to-contract checks are not implemented. |
| Workflow Orchestration | Sequence stages, handle failures, and route review cases | **Planned.** |
| Human Review | Require a person to resolve uncertain, conflicting, or failed results | **Planned.** Unverified required fields set review-required outcomes. |
| Audit Trail | Record traceable execution evidence for every run | **Partial.** In-memory extraction and verification evidence exists. Persistent audit storage is not implemented. |

## Verification design

- `VerificationService` receives the original ingested document, the extraction result, and the applicable rules.
- Document identity, content hash, document type, and page boundaries are checked before field verification.
- Candidate quotes and pages are untrusted. Offsets are derived from stored extracted text.
- Source values are parsed from documented labels and are not taken from the model extraction.
- Supported invoice fields: identifier, vendor, contract reference, currency, total.
- Supported contract fields: identifier, vendor, currency, agreed amount.
- A verified field is not an approved financial transaction.

## Trust boundaries

- Documents are untrusted data.
- Model output is untrusted data.
- Schema validity is not factual accuracy.
- Evidence existence is not field support.
- External service failure must not become success.
- Secrets stay out of version control.
- Financial transactions are out of scope for autonomous action.
- Verification is not a universal hallucination detector and does not provide general semantic understanding.

## Not implemented

- Live Gemini verification
- Business-level duplicate detection
- Cross-document business validation
- Workflow runtime
- Human-review application
- Persistent audit store
- Payment or approval actions
- Production security claims
