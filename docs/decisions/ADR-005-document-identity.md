# ADR-005: Document identity

- Status: Accepted
- Date: 2026-12-20
- Task: Day 001 Task 002

## Context

Ingestion must preserve a stable identity for a source document. A filename can change without changing the document, and the same filename can later hold different bytes. Business-level duplicate invoice detection is a separate problem and is out of scope for this task.

## Decision

- Stable content identity is the SHA-256 of the original document bytes.
- The same bytes are used for hashing and parsing.
- `document_id` for an ingested document is that content hash.
- The original filename is preserved as `source_filename` without an absolute local path.
- Metadata also records byte length, media type, document format, and page count where applicable.
- Identical bytes produce identical hashes regardless of filename.
- Modified bytes produce a different hash.
- Exact-file duplication is recognized only by identical content hashes.
- Business-level duplicate detection, such as two invoices with the same invoice number and different bytes, is not implemented.

## Consequences

- Renaming a file does not create a new content identity.
- Editing a file creates a new content identity.
- Later duplicate detection must not treat filename equality as document identity.
- Tests ING-010, ING-011, and ING-012 check deterministic hashing, filename independence, and content mutation.

## Alternatives considered

- Filename-based identity: rejected because identical content under different names would look different, and changed content under the same name would look unchanged.
- Path-based identity: rejected because absolute local paths are not stable and must not be stored as document identity.
