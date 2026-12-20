# ADR-022: Webhook and retry semantics

- Status: Accepted (local, unauthenticated prototype)
- Date: 2026-12-20
- Task: Day 003 Task 003
- Requirements: REQ-052, REQ-053, REQ-054, REQ-055
- Related: ADR-014, ADR-016, ADR-019, ADR-021

## Context

A document submission has side effects (an invoice is registered, a review item is created). Networks fail in the middle of such requests. The caller of a webhook cannot tell "AWRE never saw my request" from "AWRE stored the result and the reply was lost", so the only safe recovery is to repeat the *same* request and let AWRE's idempotency answer. The danger is a client, or an automation tool, that retries with a new key and so turns one submission into two.

## Decision

### 1. The webhook contract

`POST /webhook/awre-submit`, `multipart/form-data`, header `Idempotency-Key` (1 to 128 characters of `A-Za-z0-9._:-`, never trimmed or rewritten), file parts `contract` and `invoice`. The workflow forwards both files as binary data and the key unchanged. N8N-005 sends every byte value (0x00 to 0xFF, NUL, CR, LF, a UTF-8 text with CRLF) through n8n to a capturing server and compares the received bytes; N8N-005 confirms with the real AWRE database that the stored content hashes equal the hashes of the sent bytes, and N8N-006 that the stored key equals the sent key.

The key is chosen by the caller. The workflow never generates, derives or modifies a key. Mutation experiment B replaced the forwarded key with a new value on every submission. Sixteen tests failed. Repeating the same caller key stored two different keys, and the second call returned `DUPLICATE_BLOCKED` rather than a replay. One invoice record remained because of AWRE's duplicate detection. Details are in `docs/verification/day-003-task-003.md`.

### 2. The automation response

Every response from the workflow, success or failure, is the same versioned JSON document (`automation_version: "v1"`): `request_id` (the n8n execution id), `automation_status`, `branch`, `next_action`, `message`, `result_origin`, an `awre` object (backend HTTP status, outcome, error code, retryable flag, execution ids, review reference and state, idempotency outcome, reason codes, retry eligibility, provider mode, simulated flag, `invalid_reason`), `provenance`, `rejection`, `retry` and `safety`. No raw exception text, stack trace, path or backend body is copied into it.

### 3. Routing and HTTP status

| AWRE result | n8n branch | `automation_status` | Response HTTP |
| --- | --- | --- | --- |
| 200 `READY_FOR_HUMAN_REVIEW` | `HUMAN_REVIEW` | `HUMAN_REVIEW_REQUIRED` | 200 |
| 200 `SOURCE_VERIFICATION_REQUIRED` | `SOURCE_VERIFICATION` | `SOURCE_VERIFICATION_REQUIRED` | 200 |
| 200 `BUSINESS_EXCEPTION` | `BUSINESS_EXCEPTION` | `BUSINESS_EXCEPTION_REVIEW_REQUIRED` | 200 |
| 200 `DUPLICATE_BLOCKED` | `DUPLICATE_STOP` | `DUPLICATE_PROCESSING_STOPPED` | 200 |
| 200 `DUPLICATE_CONFLICT` | `DUPLICATE_CONFLICT` | `DUPLICATE_CONFLICT_REVIEW_REQUIRED` | 200 |
| 200 `IDEMPOTENT_REPLAY` | `REPLAY` | `REPLAY_OF_STORED_RESULT` | 200 |
| 409 `IDEMPOTENCY_KEY_CONFLICT` | `REQUEST_CONFLICT` | `REQUEST_CONFLICT` | 409 |
| 503 with `retryable: true` | `SAFE_RETRY` | `RETRY_SAFELY_WITH_SAME_KEY` | 503 |
| 400, 413, 415, 422 (not retryable) | `REQUEST_REJECTED` | `REQUEST_REJECTED` | AWRE's status |
| any other non-retryable error: 5xx, 404, 405, or a 409 that is not an idempotency-key conflict | `OPERATOR` | `OPERATOR_INTERVENTION_REQUIRED` | 502 |
| no response, timeout | `SAFE_RETRY` | `RETRY_SAFELY_WITH_SAME_KEY` | 503 |
| rejected before any backend call | `GATEWAY_REJECTED` | `REQUEST_REJECTED_AT_GATEWAY` | 400 or 422 |
| anything that fails the structural checks (including a `retryable: true` error with a status other than 503, and any status not listed above) | `FAILED_CLOSED` | `FAILED_CLOSED_INVALID_BACKEND_RESPONSE` | 502 |
| unknown route (cannot happen by construction) | `FAILED_CLOSED` | `FAILED_CLOSED_UNRECOGNIZED_ROUTE` | 502 |

HTTP 200 from the automation means "AWRE reached a stored, explainable conclusion and the workflow routed it", exactly as it does for AWRE. It does not mean the invoice is correct. The six 200 outcomes have six different statuses, and `BUSINESS_EXCEPTION_REVIEW_REQUIRED` is never `HUMAN_REVIEW_REQUIRED` (N8N-008).

### 4. Retry rules

- **No automatic retry in n8n.** The HTTP Request node has `retryOnFail: false` and a 30 000 ms timeout; the whole execution is capped at 90 s. A dropped connection and a timeout each produce exactly one backend request (N8N-018).
- **Retryable** (`SAFE_RETRY`, `retry.allowed: true`): backend unreachable, connection dropped, timeout, and AWRE's own `retryable: true` 503 errors (provider timeout, provider rate limit, provider unavailable, database busy or unavailable, rolled-back transaction, storage failure, **uncertain commit**). The `retry` object states: same key required, same contract bytes required, same invoice bytes required, new key not allowed, `outcome_uncertain` (true for `COMMIT_OUTCOME_UNCERTAIN`), and the instruction "Repeat the identical request: same Idempotency-Key, same contract bytes and same invoice bytes. Never generate a new key."
- **Uncertain commit.** AWRE may have stored the result. The workflow reports retry with `outcome_uncertain: true`, not success and not failure. Repeating the identical request returns `IDEMPOTENT_REPLAY` of the stored result with no new provider call (N8N-020, verified against the real database: one workflow row, one invoice record, one review item, a single distinct key).
- **Not retryable** (`retry: null`): authentication or configuration failures (`PROVIDER_AUTHENTICATION_FAILED`, `PROVIDER_CONFIGURATION_ERROR`), an unsupported or invalid document, an oversize upload, an idempotency conflict, an invalid backend reply. Offering a retry for these would be wrong or would hide a fault that needs a person.
- **Retry is a caller decision.** The workflow tells the caller what is safe; it does not do it. Sending the same bytes again is safe because AWRE's idempotency answers it; sending different bytes under the same key is a conflict (N8N-013, N8N-014) and nothing is changed.

### 5. Limits

The documented, bounded limits are: per-file 1 MiB and total body 2 MiB plus 16 KiB, enforced by AWRE (unchanged, and still the authoritative ones); n8n bounds of 4 MiB per form-data file (`N8N_FORMDATA_FILE_SIZE_MAX=4`) and 4 MiB payload (`N8N_PAYLOAD_SIZE_MAX=4`), deliberately looser than AWRE's so that AWRE's contract, not n8n's, decides every request AWRE can see; 30 s to the backend; 90 s per execution.

What was **observed** (n8n 2.50.16, N8N-017): a file just over AWRE's per-file limit passes n8n and is refused by AWRE with `FILE_TOO_LARGE` (HTTP 413) in the automation envelope; a 5 MiB part is refused by n8n itself with HTTP 413 in n8n's own response format and nothing reaches AWRE. It is **not** claimed that n8n stops reading the body before it parses it, and `N8N_PAYLOAD_SIZE_MAX` was not shown to be the limit that applies to multipart bodies.

A known rough edge, also observed: when the *total* body is above AWRE's total limit but below n8n's, AWRE refuses from the `Content-Length` header without reading the body. Depending on timing, n8n then sees either AWRE's 413 or a connection closed while it was still sending, which the workflow reports as `BACKEND_UNAVAILABLE` (retryable). Repeating that request fails the same way. Nothing is stored and nothing succeeds in either case; the guidance in the second case is merely unhelpful. Closing the gap needs a size pre-check in the gateway that duplicates AWRE's limit, which this task chose not to do (see "Recommended next scope" in the verification record).

### 6. Failure of n8n itself

If n8n fails before or outside the workflow (its own size limit, an internal error), the caller gets n8n's response, not the automation envelope. The caller must treat any response without `automation_version` as "no automation result" and, for a state-changing request, retry with the same key.

## Consequences

- Callers need one code path for retries and it is always "same request, same key".
- The workflow depends on AWRE's error codes and the `retryable` flag. A backend that mislabels a failure as retryable could cause a repeated, but still idempotent, request.
- An unknown or new status or outcome fails closed until the workflow is updated, which is the intended direction of failure.
