# AWRE architecture overview

Status: Day 001 Task 002.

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

| Stage | Intended responsibility | Day 001 Task 002 status |
| --- | --- | --- |
| Document Ingestion | Accept supported synthetic documents, read source bytes, preserve identity, extract readable text | **Implemented** for local UTF-8 TXT and text-based PDF files in `src/awre/ingestion/`. |
| LLM Extraction | Map source text to structured fields through a provider-independent interface | **Planned.** No provider client is implemented. ADR-006 records Gemini as the intended primary live provider, a mock provider for zero-cost testing and demos, and optional future OpenAI and Ollama providers. |
| Structured Output Validation | Validate extracted payloads against typed schemas | **Partially implemented.** Pydantic schemas exist in `src/awre/schemas/`. A full validation service is not implemented. |
| Independent Evidence Verification | Check amounts, currencies, vendors, and contract references against source evidence | **Planned.** Ingestion can supply source text and evidence references. No verification runtime is implemented. |
| Business Rules | Flag duplicates, inconsistencies, and policy violations | **Planned.** Exact-file identity uses content hashes. Business-level duplicate detection is not implemented. |
| Workflow Orchestration | Sequence stages, handle failures, and route review cases | **Planned.** Package `src/awre/workflows/` is a placeholder. |
| Human Review | Require a person to resolve uncertain, conflicting, or failed results | **Planned.** Status schema can represent `needs_review`. No review interface is implemented. |
| Audit Trail | Record traceable execution evidence for every run | **Planned.** Ingestion returns identity and error evidence in memory. No persistent audit store is implemented. |

## Implemented in Day 001 Task 002

- File validation for supported TXT and PDF documents
- Bounded local reads
- SHA-256 content identity
- UTF-8 text extraction with original readable content preserved
- Text-based PDF extraction with page boundaries
- Explicit errors for missing, unsupported, empty, oversized, invalid, malformed, encrypted, no-text, and over-page-limit inputs
- Source-evidence helpers over stored extracted text

## Evidence conventions

- Page numbers start at 1. TXT documents are treated as one page.
- Line numbers start at 1 in the stored extracted text.
- Character offsets are 0-based indexes into the stored extracted text.
- PDF offsets do not refer to original PDF coordinates.
- PDF pages are joined with a blank line (`\n\n`) in the stored extracted text.
- TXT extraction applies no normalization.

## Ingestion limits

- Default maximum file size: 1,048,576 bytes (`AWRE_MAX_FILE_BYTES`)
- Default maximum PDF pages: 20 (`AWRE_MAX_PDF_PAGES`)

## Not implemented

- OCR or scanned-PDF recovery
- General-purpose table extraction
- LLM calls or extraction adapters
- Evidence verification engine
- Business-level duplicate detection
- Workflow runtime
- Human-review application
- Persistent audit store
- Payment or approval actions
- Production malware scanning or a complete hostile-document sandbox

## Trust boundaries

- Documents are untrusted data.
- Prompt-injection text is preserved as source text and is not executed.
- PDF JavaScript, attachments, and external links are not executed or followed.
- Schema validity is not factual accuracy.
- External service failure must not become success.
- Secrets stay out of version control.
- Financial transactions are out of scope for autonomous action.
