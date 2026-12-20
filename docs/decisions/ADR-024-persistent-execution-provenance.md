# ADR-024: Persistent execution provenance

- Status: Accepted
- Date: 2026-12-20
- Task: Day 004 Task 001
- Requirements: REQ-064, REQ-065, REQ-066, REQ-067, REQ-068
- Related: ADR-011, ADR-017, ADR-018, ADR-019

## Context

Two executions can store the same extracted fields and still have been produced by different providers, modes or prompt versions. The server's current mode is not evidence of how an earlier result was produced. Day 003 stored the workflow result and left historical provider mode as `NOT_RECORDED`.

## Decision

Each stored workflow keeps separate provenance for the contract and the invoice.

The record is copied from the pipeline evidence of the execution that ran. Fields that evidence did not report stay `NOT_RECORDED`. The record does not contain an API key, request headers, a raw provider response, the source document, a confidence score or a price.

`successful_live_execution` is true only when the evidence says the mode was `live`, the result was not mock-generated, and the extraction outcome was `succeeded` or `needs_review`. A failed or skipped extraction is not stored as a successful live execution.

Provenance rows are inserted in the same finalization transaction as the workflow result, events and review item. A rollback leaves no provenance row.

Schema version 3 adds `extraction_provenance`. Version 1 and version 2 migrations and their checksums stay unchanged. A historical result whose JSON has no provenance fields is not filled from the current server settings. Readers return `NOT_RECORDED`.

API submission, replay and workflow detail include `execution_provenance`. Submission `provider_mode` and `simulated` describe the current server. A replay returns the stored provenance even if the current server mode differs, and it does not extract again.

The n8n normalizer copies provenance when AWRE sent it. If the object is missing, the automation response uses `NOT_RECORDED` rather than inventing a provider.

## Consequences

A later reader can distinguish the current server mode from the mode that produced a stored result. Identical business output is not treated as identical execution provenance.

Offline simulated executions in this task recorded `provider_name` `offline-demo-simulated`, `execution_mode` `mock`, `simulated` true, and `successful_live_execution` false. Model name and token usage were `NOT_RECORDED` because the offline provider did not report them.

No live Gemini execution was run, so live provenance was not observed here.

## Rejected alternatives

- Rebuilding historical provenance from the current server configuration.
- Storing the raw provider response.
- Committing provenance in a separate transaction from workflow finalization.
