# AWRE architecture overview

Status: Day 001 Task 005.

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

| Stage | Intended responsibility | Day 001 Task 005 status |
| --- | --- | --- |
| Document Ingestion | Accept supported synthetic documents, preserve identity, extract readable text | **IMPLEMENTED, OFFLINE VERIFIED** for local UTF-8 TXT and text-based PDF files. |
| LLM Extraction | Map source text to structured fields through a provider-independent interface | **IMPLEMENTED, OFFLINE VERIFIED.** Default execution is mock. Live Gemini is **PENDING**. |
| Structured Output Validation | Validate extracted payloads against typed schemas | **IMPLEMENTED, OFFLINE VERIFIED.** |
| Independent Evidence Verification | Check claimed fields against source evidence | **IMPLEMENTED, OFFLINE VERIFIED** for documented labeled synthetic layouts. |
| Foundation orchestration | Connect ingestion through verification and return a foundation outcome | **IMPLEMENTED, OFFLINE VERIFIED.** |
| Business Rules | Flag duplicates, inconsistencies, and policy violations | **NOT IMPLEMENTED.** |
| Workflow Orchestration | Sequence later stages and route review cases | **NOT IMPLEMENTED** beyond the Day 001 foundation pipeline. |
| Human Review | Require a person to resolve uncertain or failed results | **NOT IMPLEMENTED.** Review-required outcomes are recorded. |
| Audit Trail | Persist execution evidence | **Partial.** In-memory evidence exists. Persistent storage is **NOT IMPLEMENTED.** |

## Foundation outcomes

- `INGESTION_FAILED`
- `PROVIDER_FAILED`
- `RESPONSE_VALIDATION_FAILED`
- `EXTRACTION_INCOMPLETE`
- `VERIFICATION_FAILED`
- `REVIEW_REQUIRED`
- `VERIFIED_WITHIN_SUPPORTED_SCOPE`

A verified foundation outcome is not financial approval.

## Trust boundaries

- Documents and model output are untrusted data.
- Schema validity is not factual accuracy.
- Evidence existence is not field support.
- Provider failure must not become success.
- Live Gemini execution is opt-in and was not run in Task 005.
- Secrets stay out of version control.
