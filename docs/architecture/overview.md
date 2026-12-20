# AWRE architecture overview

Status: Day 001 Task 003.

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

| Stage | Intended responsibility | Day 001 Task 003 status |
| --- | --- | --- |
| Document Ingestion | Accept supported synthetic documents, read source bytes, preserve identity, extract readable text | **Implemented** for local UTF-8 TXT and text-based PDF files. |
| LLM Extraction | Map source text to structured fields through a provider-independent interface | **Implemented offline.** Mock provider and Gemini adapter exist. Default execution is mock. Live Gemini verification is pending. |
| Structured Output Validation | Validate extracted payloads against typed schemas | **Implemented** for extraction response parsing and domain schema conversion. |
| Independent Evidence Verification | Check amounts, currencies, vendors, and contract references against source evidence | **Planned.** Extraction stores candidate quotes only. |
| Business Rules | Flag duplicates, inconsistencies, and policy violations | **Planned.** |
| Workflow Orchestration | Sequence stages, handle failures, and route review cases | **Planned.** |
| Human Review | Require a person to resolve uncertain, conflicting, or failed results | **Planned.** Incomplete or failed extraction sets review-required status. |
| Audit Trail | Record traceable execution evidence for every run | **Partial.** In-memory execution evidence exists. Persistent audit storage is not implemented. |

## Extraction design

- `ExtractionService` depends on `ExtractionProvider`.
- Mock is the default and uses no network.
- Gemini uses the official `google-genai` SDK and is blocked unless live execution is explicitly enabled.
- Provider execution success, parsing, schema validity, completeness, candidate evidence, semantic correctness, business validation, and human approval are separate layers.

## Structured output limits

Gemini structured output constrains JSON shape. It does not prove that values are present in the source, factually correct, or approved. Local Pydantic validation remains required.

## Prompt injection limits

Prompts mark document text as untrusted data and prohibit following embedded instructions. Prompts are not a complete prompt-injection defense.

## Not implemented

- Live Gemini verification
- Independent semantic validation
- Business-level duplicate detection
- Workflow runtime
- Human-review application
- Persistent audit store
- Payment or approval actions
- Production security claims

## Trust boundaries

- Documents are untrusted data.
- Model output is untrusted data.
- Schema validity is not factual accuracy.
- External service failure must not become success.
- Secrets stay out of version control.
- Financial transactions are out of scope for autonomous action.
