# ADR-021: External automation boundaries (n8n)

- Status: Accepted (local, unauthenticated prototype; not a production design)
- Date: 2026-12-20
- Task: Day 003 Task 003
- Requirements: REQ-050, REQ-051, REQ-053, REQ-056, REQ-057
- Related: ADR-004, ADR-019, ADR-020, ADR-022

## Context

AWRE decides. It extracts, verifies, validates, de-duplicates, stores and routes, and it exposes the result through a versioned REST API (ADR-019). The next step is to let an external automation tool receive documents from somewhere else and act on the result. The risk is that the automation tool quietly becomes a second decision engine: re-checking amounts, re-implementing duplicate detection, "helpfully" retrying with a fresh key, or treating an HTTP 200 as "all good". Each of those silently weakens a guarantee AWRE already enforces and tests.

## Decision

### 1. AWRE is the only decision engine

The n8n workflow performs transport and routing only:

| Does | Does not |
| --- | --- |
| accept a multipart request and check its **structure** (key present and well formed, exactly two file parts) | read, parse or interpret document content |
| forward both files and the key to a fixed URL | compare amounts, vendors, dates or contract references |
| check the **structure** of the reply (version, field types, known outcome, approval flags) | classify duplicates, decide idempotency, create or change review items |
| map each documented AWRE outcome to a named branch and a next action | approve, pay, close, notify or send anything |

A static test (N8N-002) searches the three Code nodes for domain vocabulary (`total_amount`, `invoice_id`, `vendor`, `Decimal`, `parseFloat`, `tolerance`, `fingerprint`, hashing calls) and fails if any appears; this is a vocabulary check, not a proof that no domain logic exists. Native nodes (Webhook, IF, HTTP Request, Switch, Set, Respond to Webhook) do everything except three small Code nodes: request gate, response normalizer and response assembler. The Code nodes are checked statically to contain no `require`, `import`, `fetch`, URL, `$env`, `process.`, `eval` or `Function(` and to stay under 120 lines each (N8N-002). That is a source check, not a sandbox proof. In addition the instance is started with `N8N_BLOCK_ENV_ACCESS_IN_NODE=true`, and the nodes that could run commands or touch files are excluded with `NODES_EXCLUDE` (the exact list is `EXCLUDED_NODES` in `integrations/n8n/stack.py`). Whether the exclusion is enforced when a workflow is imported was not separately tested.

### 2. Fail closed

A reply is routed only if it passes every structural check: JSON object, `api_version == "v1"`, `data` object, `outcome` in the six HTTP 200 outcomes, a non-empty execution identifier, `financial_approval === false` and `payment_action === false` (strict booleans; `"false"`, `0` and a missing field fail), string reason codes, a known idempotency outcome, a boolean retry flag, a known provider mode, replay fields consistent with the outcome, and a review reference for every outcome that AWRE stores a review item for. A non-200 reply must be a well-formed error envelope and is routed by explicit rules. Anything that matches no rule becomes `INVALID_BACKEND_RESPONSE` (HTTP 502, branch `FAILED_CLOSED`), and an unknown route in the Switch node goes to a dedicated fail-closed branch. There is no default that leads to the human-review branch. Mutation C routed an unknown outcome, including `APPROVED`, to the human-review branch and failed 8 tests. Mutation D removed the approval-flag check and failed 6 tests. No coverage beyond those experiments is claimed. See `docs/verification/day-003-task-003.md`.

### 3. Existing review items only

AWRE creates the review item in the same transaction as the result. The automation reports its identifier and state. It never calls a review endpoint. The workflow has one outbound HTTP node and it is `POST /api/v1/workflows`. N8N-023 sends the same request sequence through n8n and straight to AWRE against two fresh databases and requires identical database pictures and provider-call counts and zero review decisions; N8N-026 requires every response's safety block to be all false, no decision rows and every review state still `OPEN`.

### 4. Fixed trusted destination and inputs

The destination URL is a literal in the exported workflow (`http://127.0.0.1:8000/api/v1/workflows`), not an expression. The webhook accepts exactly two file parts, `contract` and `invoice`, and the `Idempotency-Key` header. A third file part or any text field (a URL, a path, a provider or model name, an API key, a payment or approval instruction) is rejected with `UNEXPECTED_INPUT` before any backend call and the submitted value is not echoed (N8N-015, runtime: the capturing backend saw zero requests). Query strings and extra headers are not forwarded (N8N-027, runtime).

### 5. Isolation

The integration runs in a git-ignored runtime directory with a pinned Node.js and n8n, its own user folder, `USERPROFILE`/`HOME` redirected into that directory, and a minimal explicit environment for both child processes (built from an allow-list, not inherited, so no Gemini key and no unrelated credential; N8N-028 checks the constructed environment). Both services bind to `127.0.0.1` (verified from the listening sockets, N8N-025). Telemetry, version checks, templates, the AI assistant and community packages are disabled. The owner's `.env` is neither read nor passed on; AWRE runs in offline mode.

### 6. Provenance of provider mode

AWRE returns the server's *current* provider mode with each response but does not persist it with historical records. The automation response therefore contains `current_server_provider_mode` and `current_server_simulated` and sets `historical_provider_mode` to the literal `NOT_RECORDED`; a replay is labelled `STORED_RESULT_REPLAY`. The workflow invents no historical metadata.

## Alternatives considered

- **Re-check key facts in n8n** (for example compare totals again). Rejected: two implementations drift, and the automation would then be able to disagree with AWRE.
- **Let n8n create or close review items through the review API.** Rejected for this task: it adds an action with consequences and no requirement asks for it.
- **A Code node for everything.** Rejected: it hides the routing from the editor and makes the workflow a script in a box.
- **Authenticate the webhook with a header credential.** Deferred: it adds a credential to manage, which this task forbids exporting. The webhook is therefore documented as unauthenticated and loopback-only.

## Consequences

- Adding a new AWRE outcome requires adding a Switch rule and a branch; until then the new outcome fails closed and cannot be mistaken for a success. N8N-021 pins this behavior.
- The workflow duplicates the list of AWRE outcomes (six success outcomes plus error mappings). This is a deliberate, tested contract copy, not logic.
- The prototype has no authentication on the webhook and no TLS. Anything that can reach 127.0.0.1:5678 can submit documents. It must not be exposed.
- The workflow cannot prove that the document bytes are what the original sender meant; it proves they are what it received (N8N-005).
