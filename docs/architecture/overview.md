# AWRE architecture overview

Status: Day 002 Task 001.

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

| Stage | Intended responsibility | Day 002 Task 001 status |
| --- | --- | --- |
| Document Ingestion | Accept supported synthetic documents, preserve identity, extract readable text | **IMPLEMENTED, OFFLINE VERIFIED** for local UTF-8 TXT and text-based PDF files. |
| LLM Extraction | Map source text to structured fields through a provider-independent interface | **IMPLEMENTED, OFFLINE VERIFIED.** Default execution is mock. Live Gemini is **PENDING**. |
| Structured Output Validation | Validate extracted payloads against typed schemas | **IMPLEMENTED, OFFLINE VERIFIED.** |
| Independent Evidence Verification | Check claimed fields against source evidence | **IMPLEMENTED, OFFLINE VERIFIED** for documented labeled synthetic layouts. |
| Foundation orchestration | Connect ingestion through verification and return a foundation outcome | **IMPLEMENTED, OFFLINE VERIFIED.** |
| Business Rules | Flag duplicates, inconsistencies, and policy violations | **PARTIALLY IMPLEMENTED, OFFLINE VERIFIED.** `awre.business` implements a verified input gate and demonstration policy `business-policy-v1` (RULE-001 to RULE-005: contract reference, vendor, currency, exact amount, required information) for one contract and one invoice. Duplicate detection, taxes, installments, partial payments, and amendments are **NOT IMPLEMENTED.** See ADR-012. |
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

## Trust boundaries

- Documents and model output are untrusted data.
- Schema validity is not factual accuracy.
- Evidence existence is not field support.
- Provider failure must not become success.
- Business rules run only on evidence-verified fields. An extraction error is never reported as a vendor discrepancy.
- Live Gemini execution is opt-in. It was run once in Day 001 and not at all in Day 002 Task 001.
- Secrets stay out of version control.
