# AWRE requirements

Status: Day 005 Task 003.

These requirements govern implementation. A requirement listed here is not evidence that the corresponding runtime capability already exists; the traceability table states the coverage actually implemented. Day 002 Task 003 adds workflow orchestration and exception routing (REQ-022 to REQ-025, WF-001 to WF-040). Day 003 Task 001 adds durable SQLite persistence and atomic workflow finalization (REQ-026 to REQ-037, PER-001 to PER-041). Day 003 Task 002 adds a local FastAPI backend and review-state management (REQ-038 to REQ-049, API-001 onwards and REV-001 onwards). Day 003 Task 003 adds an isolated local n8n integration (REQ-050 to REQ-059, N8N-001 to N8N-028). Day 004 Task 001 adds system hardening: non-destructive n8n updates, stack lifecycle safety, oversized-request classification, and persistent execution provenance (REQ-060 to REQ-069, REL-001 to REL-028). Day 004 Task 002 adds engineering quality gates, static analysis, coverage, security assessment, structured operational logging, an offline performance benchmark, and CI (REQ-070 to REQ-081, QG-001 onwards). Day 004 Task 003 adds bounded live Gemini validation through the real n8n webhook, FastAPI, persistence and review path (REQ-082 to REQ-093, LIVE-001 onwards). Day 005 Task 001 adds a local operations dashboard served by the existing FastAPI application (REQ-094 to REQ-107, DASH-001 onwards). Day 005 Task 002 adds reproducible local startup and an isolated product demonstration (REQ-108 to REQ-119, DEMO-001 onwards). Day 005 Task 003 prepares the first stable portfolio prototype release (REQ-120 to REQ-135, PORT-001 onwards). None of this claims financial approval, payment handling, production authentication, production readiness, or general extraction accuracy.

## Requirement statements

- **REQ-001.** accept supported synthetic contract and invoice documents.
- **REQ-002.** extract readable source text and preserve document identity.
- **REQ-003.** represent extracted data using explicit typed schemas.
- **REQ-004.** missing or uncertain required information shall never be silently fabricated.
- **REQ-005.** extracted information shall include source evidence references wherever available.
- **REQ-006.** schema validity shall not be treated as proof of factual accuracy.
- **REQ-007.** invoice amounts, currencies, vendor identities, and contract references shall be independently checked where supported by available evidence.
- **REQ-008.** duplicate or inconsistent records shall be flagged.
- **REQ-009.** uncertain, conflicting, or failed processing results shall require human review.
- **REQ-010.** every processing run shall produce traceable execution evidence.
- **REQ-011.** external service failures shall not produce false success states.
- **REQ-012.** secrets and sensitive document contents shall not be committed.
- **REQ-013.** documents shall be treated as untrusted data, not as executable instructions.
- **REQ-014.** the system shall not initiate payments or autonomously approve financial transactions.
- **REQ-015.** local configuration shall be loaded deterministically from the process environment and an ignored local `.env` file, without leaking secrets and without silently accepting malformed configuration.
- **REQ-016.** business validation shall run only on a contract and an invoice whose source verification evidence is present, consistent, and complete; all other inputs shall be blocked or rejected, never evaluated.
- **REQ-017.** business validation shall check, for a verified contract and invoice pair, the contract reference, vendor identity, currency, contractual amount, and required-information completeness under a documented, versioned demonstration policy.
- **REQ-018.** business validation results shall be structured, traceable to verification evidence, distinguish extraction reliability problems from business exceptions, preserve original extracted values, and never approve or pay.
- **REQ-019.** duplicate detection shall use only independently verified values. It shall distinguish exact file duplicates (identical ingested content hash) from business-level duplicates (same documented business identity), and shall flag records that share a business identity but carry conflicting verified data. Missing or unverifiable identity information shall require review.
- **REQ-020.** invoice submissions shall be idempotent under an explicit idempotency key and a documented canonical request fingerprint. Replays shall return the original result without a second registry mutation, key reuse with a different request shall be an explicit conflict, and existing records shall never be silently overwritten.
- **REQ-021.** deduplication shall record traceable audit evidence, handle registry failures explicitly without producing a false success, remain independent of LLM providers and storage technology, and never approve or pay.
- **REQ-022.** a deterministic workflow shall connect the existing foundation pipeline, business validation, and deduplication for one contract and one invoice through explicit states and a documented transition table, reject invalid transitions, never mark a stage that did not execute as completed, and never approve or pay.
- **REQ-023.** a centralized, versioned routing policy shall map every combination of component outcomes to exactly one terminal routing outcome by a documented precedence, shall fail closed on any unexpected, missing, or unsupported component outcome, and shall classify every exception into a structured category with an explicit retry disposition.
- **REQ-024.** the workflow shall be idempotent under a workflow idempotency key and a canonical workflow request fingerprint that covers both documents' content identities and the business, deduplication, and workflow policy versions; a replay shall create no second invoice record and no second review item, and key reuse with any different request component shall be an explicit conflict.
- **REQ-025.** every workflow execution shall produce ordered, in-memory execution evidence of actual events only, linked to the existing extraction, verification, business, and deduplication evidence, and shall create a review item (a recommendation, never an approval) for the routing outcomes that need a person.
- **REQ-026.** registered invoice identities shall be persisted in a SQLite database, survive closing and reopening the database and a separate-process restart, be immutable, preserve exact `Decimal` values, and have uniqueness of business identity and of content hash enforced by database constraints.
- **REQ-027.** invoice-level deduplication results shall be persisted under the invoice-level idempotency key, validated when loaded, and replayed after a reopen with the semantics of the in-memory registry.
- **REQ-028.** workflow idempotency shall be durable: a stored terminal result shall be replayed after a reopen without any provider call, a key reused with a different invoice, contract, or policy version shall be an explicit conflict, invoice-level and workflow-level keys shall remain separate namespaces, and keys shall be retained indefinitely (no automatic expiry).
- **REQ-029.** terminal workflow executions and their ordered events shall be persisted with all policy versions, document identities, references, reason codes, retry eligibility, and approval and payment flags, and shall round-trip without loss.
- **REQ-030.** review items shall be persisted with unique identity, exactly one per stored execution that needs a person, linked by foreign key to their execution, and never duplicated by a replay or a retry.
- **REQ-031.** workflow finalization with the SQLite stores shall be atomic: invoice registration, the deduplication result, the workflow terminal result, its events, and the review item shall be committed in one SQLite transaction or all rolled back; the workflow idempotency key and the duplicate identity shall be rechecked inside that transaction; no provider or network call shall occur inside it.
- **REQ-032.** failures at defined points inside the finalization transaction shall roll back all applicable changes and shall be reported as retryable failures; a failure after a successful commit shall be reported as an uncertain commit outcome and a retry shall discover the committed result without duplicating any record; rolled back, committed, and uncertain outcomes shall be distinguished.
- **REQ-033.** after a restart (database reopened with newly constructed services, and a separate operating-system process), previously committed results shall be replayed or classified by the same policy, and rolled back work shall be absent.
- **REQ-034.** database integrity shall be enforced and verified independently: foreign keys enabled on every connection, unique and check constraints, parameterized SQL only, `PRAGMA integrity_check` and `foreign_key_check` clean, and malformed or inconsistent stored data shall be rejected explicitly when loaded rather than coerced.
- **REQ-035.** concurrent submissions through separate connections shall produce no duplicate invoice record, no second terminal result under one key, no duplicate review item, no partial state, and the documented conflict classifications; lock contention shall be bounded and explicit.
- **REQ-036.** the database shall carry an explicit schema version in a migrations table with checksums; initialization shall be deterministic and repeatable, shall reject an unsupported newer schema and a tampered migration record, and shall never delete or recreate existing data on failure.
- **REQ-037.** database failures shall map to explicit domain or operational failure results and never to a success; the in-memory implementations and their behavior shall remain available and unchanged; the database shall not store source documents or raw provider responses; no approval or payment action shall exist; database files shall not be tracked by Git.
- **REQ-038.** the existing system shall be exposed through a small FastAPI application built by an application factory with injectable database configuration, provider factory, workflow-service factory, upload limits and runtime configuration; the domain, routing, workflow and persistence packages shall not import FastAPI; the application shall reuse `open_stores()`, `WorkflowService` and the finalization boundary rather than replace or duplicate them; each request shall create, use and close its own SQLite session in one thread, shall never share a session with a concurrent request, and shall not run synchronous document processing on the event loop.
- **REQ-039.** the default API mode shall be offline and simulated. The offline provider shall answer only for the identified bundled synthetic demonstration documents, shall be labeled simulated, shall refuse every other document explicitly without fabricating an extraction, and shall not reuse test expected-value fixtures as an extraction implementation. Live Gemini shall be a separately configured mode enabled only by trusted server configuration; an HTTP request shall not be able to enable it, supply credentials, select a provider, or choose an external endpoint; there shall be no silent fallback from Gemini to the offline provider. The API, its tests and its demo shall not read the owner's `.env` file in offline mode.
- **REQ-040.** `POST /api/v1/workflows` shall accept a multipart request with one contract file and one invoice file and a required `Idempotency-Key` header for the existing TXT and text-based PDF formats. The request body, each file and the multipart structure shall be bounded independently of `Content-Length`. File type shall not be trusted from the filename, extension or declared MIME type alone. Client filenames shall never be used as filesystem paths; files shall be written under application-controlled, isolated temporary directories that are removed after every request, and no filesystem path shall be exposed.
- **REQ-041.** a submission shall run the existing `WorkflowService` with the persistent registry, ledger and finalization boundary and shall implement no extraction, verification, business or routing logic in the HTTP layer. The response shall preserve the workflow outcome, document identities, reason codes, execution references, review item reference, retry eligibility, idempotency outcome and provider mode, and shall always carry `financial_approval = false` and `payment_action = false`.
- **REQ-042.** the API shall use a versioned (`api_version = "v1"`) JSON response envelope and a documented, tested mapping from workflow outcomes and failures to HTTP statuses and stable machine-readable error codes. A successful HTTP status shall not imply successful business validation. An unknown or unexpected outcome shall fail closed to a server error. Errors shall expose no stack trace, credential, raw SDK error, SQL, absolute path or raw provider request or response. For an uncertain commit the response shall instruct the client to retry the same request with the same idempotency key, and the server shall never generate a new key.
- **REQ-043.** the API shall provide `GET /health`, `GET /api/v1/workflows`, `GET /api/v1/workflows/{execution_id}`, `GET /api/v1/invoices`, `GET /api/v1/reviews` and `GET /api/v1/reviews/{review_item_id}` through dedicated read methods with no SQL in HTTP handlers, validation of persisted models on load, bounded pagination, a stable documented order, documented filters, explicit 404 for an unknown resource, and dedicated response schemas that expose no complete source document or provider configuration. Health shall not call any provider.
- **REQ-044.** `GET /api/v1/metrics` shall report only counts computed from persisted rows, read in one consistent snapshot, with documented definitions and limitations. It shall not report replays, conflicts, failures, provider calls or latencies, which are not recorded.
- **REQ-045.** review management shall add the states `OPEN`, `ACKNOWLEDGED`, `CORRECTION_REQUESTED` and `CLOSED` with an explicit transition table. `POST /api/v1/reviews/{review_item_id}/decision` shall accept a disposition, an optional bounded note and the expected review version, shall record an append-only decision event (decision identity, review item, previous state, new state, resulting version, timestamp, note), shall update the state and write that event in one transaction, shall reject a stale version and an invalid transition explicitly, shall never alter the original workflow result, review item evidence or invoice record, shall make no claim of reviewer identity, and shall never approve, accept or pay anything. Closing a review closes the review case only.
- **REQ-046.** review state and decision history shall be added by a new versioned migration (schema version 2). The published version 1 migration and its checksum shall not change. Existing databases shall migrate in place without data loss, existing review items shall become `OPEN` at version 1, and the migration shall be repeatable and shall never recreate a database.
- **REQ-047.** the OpenAPI document served at `/openapi.json` and the interactive documentation at `/docs` shall describe the multipart fields, the idempotency header, response and error schemas, domain outcomes, HTTP mappings, review transitions, pagination, runtime modes and security limitations, with synthetic examples only and no credentials.
- **REQ-048.** the API shall run locally on `127.0.0.1` by default. It is a local demonstration API with no authentication, authorization or TLS and shall not be described as publicly deployable. A reproducible offline demonstration (`scripts/offline_api_demo.py`) shall run against an isolated temporary database, label simulated provider results, require no API key, perform a real loopback HTTP smoke test, and stop every server it started.
- **REQ-049.** the API shall not implement n8n, external webhooks, a dashboard, production authentication, financial approval, payment execution, extraction caching or automatic idempotency-key expiry.
- **REQ-050.** (Day 003 Task 003) AWRE remains the only decision engine. An n8n workflow shall receive documents and call the AWRE REST API but shall not re-implement semantic verification, financial comparison, duplicate detection, idempotency or review-state logic. Native n8n nodes shall be used wherever practical; the only Code nodes are request validation, response normalization and response assembly.
- **REQ-051.** the integration shall run in an isolated, git-ignored local n8n runtime (pinned Node.js and n8n versions, dedicated user folder, no change to any personal n8n instance), with AWRE and n8n bound to `127.0.0.1` only, telemetry and non-essential external integrations disabled, and a clean child-process environment that carries no Gemini key or other unrelated credential. No public tunnel, paid service, live provider request or administrator action shall be used.
- **REQ-052.** the production webhook `POST /webhook/awre-submit` shall accept multipart `contract` and `invoice` parts and a required `Idempotency-Key` header, shall forward both documents as binary data (byte sequences preserved) and the key (unchanged) to the fixed trusted URL `POST http://127.0.0.1:8000/api/v1/workflows`, and shall refuse extra parts, destination URLs, paths, provider overrides, credentials, payment instructions and approval instructions. Behavior with respect to limits shall be documented and shall rely only on bounds that were observed to be enforced; AWRE's upload limits remain authoritative.
- **REQ-053.** the workflow shall validate the structure of every AWRE response before routing and shall fail closed on an unknown outcome, a missing field, an invalid format, invalid JSON, a non-`v1` envelope or a success whose `financial_approval` or `payment_action` is not exactly `false`. It shall route the nine documented AWRE outcomes to distinct branches, and an HTTP 200 `BUSINESS_EXCEPTION` or `SOURCE_VERIFICATION_REQUIRED` shall never be routed as a normal success.
- **REQ-054.** the workflow shall return a sanitized, versioned automation response that preserves the HTTP status, AWRE outcome, execution identifier, original execution identifier for a replay, review item reference, idempotency outcome, reason codes, retry eligibility and provider mode. A replay shall be labeled as a stored result and never as fresh output. The backend does not persist provider mode with historical records; the response shall distinguish the current server mode from historical provenance and shall not invent historical metadata. No raw exception text, stack trace, path or credential shall appear in it.
- **REQ-055.** automatic submission retries in n8n shall be disabled and timeouts shall be bounded. Every retryable condition (backend unavailable, timeout, provider timeout or rate limit, database busy, uncertain commit) shall return explicit guidance to repeat the same request with the same key, the same contract bytes and the same invoice bytes. A new key shall never be generated automatically. Authentication, configuration and other non-retryable failures shall not be marked retryable. No request shall produce a fabricated `READY_FOR_HUMAN_REVIEW` response.
- **REQ-056.** the workflow shall use existing review item references only. It shall not create a review item, overwrite an invoice record, approve or close a case, approve or pay anything, or send e-mail, chat or other notifications, and the automation response shall state `financial_approval = false` and `payment_action = false`.
- **REQ-057.** the exported workflow `integrations/n8n/workflows/awre-document-processing.json` shall be exported from a real n8n instance, sanitized of credentials, instance and account identifiers, execution data and private paths without breaking execution, re-imported into the pinned n8n and executed. n8n runtime data and logs shall not be tracked.
- **REQ-058.** `scripts/start_local_stack.ps1` shall verify dependencies, start AWRE (offline) and the isolated n8n from documented runtime directories, check readiness, print the actual URLs, refuse an occupied port explicitly, stop only processes it started, and never load or display secrets.
- **REQ-059.** verification shall distinguish static, offline-application and actual-n8n-runtime tests. The default Python suite shall run without n8n; the n8n runtime suite shall be a separate explicit command. Controlled mutation experiments and an offline end-to-end demo (`scripts/offline_n8n_demo.py`, labeled SIMULATED) shall be run against actual n8n executions, and a workflow that was not executed shall not be called verified. The unauthenticated prototype shall not be described as production-ready.
- **REQ-060.** (Day 004 Task 001) updating the isolated n8n workflow shall not delete or recreate the n8n user directory, the n8n database, the encryption state, the owner account, unrelated workflows or credentials. The update shall use the pinned n8n CLI (`import:workflow`, `unpublish:workflow`, `publish:workflow`) and shall verify that the published workflow, not only the draft, serves requests. The hash marker shall be written only after that verification. A failed import, failed publication or interrupted update shall leave the previous published workflow and the account data intact, and a retry shall be safe. A local git-ignored backup shall be taken before the owner's instance is modified. Destructive fault injection shall use temporary instances only.
- **REQ-061.** the stack launcher shall stop a process only after verifying that the recorded process identity still matches the process it started. A stale PID file or a reused PID shall not stop an unrelated process. An occupied port shall be rejected without stopping the listener. Concurrent launcher starts shall not create conflicting runtime state. Partial startup failure shall stop only the processes that start created. All listeners remain loopback-only.
- **REQ-062.** the exported workflow calls AWRE on port 8000. The launcher may configure that trusted local port only by rewriting the imported copy for `127.0.0.1`. A webhook caller shall not supply the destination. An unsupported port value shall be rejected.
- **REQ-063.** a confirmed oversized upload at the gateway shall return HTTP 413 or an explicit non-retryable size rejection. It shall not be classified as `BACKEND_UNAVAILABLE` or as retryable. The check shall use bytes actually received, not only `Content-Length`. AWRE's independent upload and ingestion limits remain in force. A rejected upload shall create no invoice, workflow or review record. If a connection fails and the cause is unknown, the response shall not invent a size diagnosis. A genuine backend outage remains retryable.
- **REQ-064.** each stored workflow execution shall persist separate extraction provenance for the contract and the invoice, captured from the execution evidence that actually ran. Available fields are document identity, extraction execution id, provider name, execution mode, simulated classification, configured model, response model if reported, prompt version, and token usage if reported. Unavailable fields are `NOT_RECORDED`. Provenance shall not contain API keys, request headers, raw provider responses, complete source documents, confidence scores or prices.
- **REQ-065.** provenance shall be written in the same atomic finalization transaction as the workflow result. A rollback shall leave no provenance row. A failed or skipped extraction shall not be stored as a successful live execution.
- **REQ-066.** schema version 3 shall be an additive migration. Version 1 and version 2 migrations and their checksums shall not change. Historical rows created before provenance support shall be returned as `NOT_RECORDED`. Current server settings shall not be used to reconstruct historical provenance.
- **REQ-067.** submission, historical workflow detail and idempotent replay responses shall distinguish the current server mode from the original execution provenance. A replay shall return the stored provenance even if the current server mode differs, and shall not re-extract. Idempotency semantics are unchanged. Approval and payment flags remain false.
- **REQ-068.** the n8n normalizer shall preserve available provenance from the AWRE response and shall not invent missing provenance values. A replay shall be labeled as a stored result.
- **REQ-069.** Day 004 verification shall keep the default suite separate from the n8n runtime suite, run controlled mutations A to D against temporary instances or targeted tests, and shall not mark static analysis or live Gemini as passed. The n8n npm deprecation shall be documented. This task shall not upgrade n8n to version 3.
- **REQ-070.** (Day 004 Task 002) quality tools shall be pinned in a dedicated extra, separate from runtime and from the existing test extra. Documented commands shall run Ruff linting, Ruff formatting checks, Mypy, coverage, Bandit and pip-audit. Existing runtime dependency pins shall not be changed merely to obtain a passing check.
- **REQ-071.** Ruff shall lint and check formatting for the project. Genuine findings shall be fixed with minimal changes. Blanket exclusions, global `noqa` directives and broad suppressions shall not be used to hide findings. Any remaining exception shall be narrowly justified.
- **REQ-072.** Mypy shall type-check `src/awre` under a documented configuration. Genuine type inconsistencies at provider, pipeline, workflow, persistence, API, registry, ledger and review boundaries shall be fixed. Meaningful types shall not be replaced with `Any` merely to silence diagnostics. Strict mode shall not be claimed unless it was enabled and passed.
- **REQ-073.** line and branch coverage of `awre` shall be measured from the default suite and reported by package. Coverage does not prove correctness. A threshold, if introduced, shall be derived from the observed baseline. Python coverage shall stay separate from n8n JavaScript coverage. Targeted tests may be added for high-risk untested branches; trivial tests whose only purpose is a higher percentage shall not be added.
- **REQ-074.** a scoped security assessment shall review secret handling, untrusted documents, prompt-injection boundaries, upload limits, filename sanitization, SQL parameterization, API error sanitization, loopback binding, process identity, workflow-export sanitization, runtime backups and dependency advisories. Findings shall be classified as confirmed, potential, false positive, or accepted local-prototype limitation. The unauthenticated API and webhook shall be distinguished from the n8n editor owner sign-in. Absence of reported vulnerabilities is not a claim that the system is secure.
- **REQ-075.** targeted reliability experiments shall test workflow routing and result-model invariants independently, review SQL version guards and uniqueness independently of the pure-domain check where practical, and confirm that gateway, API and ingestion upload limits are exercised in their documented responsibilities. Mutations shall use temporary data, record observations, and be restored. Tests shall not manufacture mutation failures by inspecting source strings.
- **REQ-076.** operational logs may record correlation or execution id, component, outcome, stable reason code, duration, retry eligibility and provider mode. Logs shall not contain raw document text, credentials, private paths or unrestricted provider responses. Historical workflow evidence shall not be rewritten. Stored metrics shall not be described as historical failure or replay counts unless that data is collected and verified.
- **REQ-077.** `scripts/benchmark_workflows.py` shall measure labeled offline workflow scenarios on a temporary SQLite database with a monotonic clock. It shall record environment, sample counts, median, P95, min, max, errors, provider calls and persisted counts, and it shall verify correctness. Simulated-provider latency is not live Gemini latency. Timing is not a unit-test assertion. The harness itself shall have deterministic tests.
- **REQ-078.** GitHub Actions CI shall run on push to `main`, on pull requests, and by manual dispatch. It shall use least-privilege permissions, shall not use `pull_request_target`, shall not expose secrets, and shall not require a Gemini key, `.env`, a paid n8n account or the owner's runtime database. Default CI shall run the offline suite, lint, format, types, coverage and static security checks. The n8n runtime suite shall remain a separate explicit job. A YAML file alone is not evidence that CI passed.
- **REQ-079.** a fresh checkout shall be able to install pinned dependencies, run the default suite, run static analysis, generate coverage, build the distribution if supported, and run a documented offline demonstration. The built distribution shall be inspected for secrets, databases and unexpected files. This task does not publish to PyPI or deploy.
- **REQ-080.** Day 004 Task 002 verification shall report each required gate as PASS, FAIL, NOT RUN or INCOMPLETE. An aborted command is not a PASS. Four earlier aborted commands from Day 004 Task 001 remain non-results.
- **REQ-081.** Windows-only process and port checks shall remain in the default suite. On Linux they may be skipped only with an explicit platform limitation. Failing tests shall not be deleted to make CI pass.
- **REQ-082.** (Day 004 Task 003) live end-to-end validation shall use an isolated loopback API, SQLite database and n8n instance. The owner's normal offline stack, database, account and workflows shall not be used for the live experiment. The Gemini key shall be loaded only by the existing application configuration loader and shall not be printed, copied, committed or passed to n8n.
- **REQ-083.** live generation shall require an explicit `--live` opt-in, `AWRE_API_MODE=gemini`, `AWRE_PROVIDER=gemini`, `AWRE_ENABLE_LIVE_LLM=true` and an explicit model. There shall be no mock fallback and no automatic generation retry. The Gemini adapter shall keep SDK retry attempts at 1.
- **REQ-084.** the live experiment shall enforce a maximum of four outbound generation attempts across the whole run. The provider boundary shall record the attempt count without logging credentials, requests or raw responses. If the limit cannot be enforced, live requests shall not start.
- **REQ-085.** independent expectations for the matching and overbilling fixtures shall be recorded from the source documents and existing expected-value fixtures before the live run. Expected routing shall not be forced if Gemini output fails verification.
- **REQ-086.** Experiment A shall submit the synthetic matching contract and invoice through the real n8n webhook. When extraction and verification succeed, the expected workflow outcome is `READY_FOR_HUMAN_REVIEW` and the automation status is `HUMAN_REVIEW_REQUIRED`. Financial approval and payment action shall remain false.
- **REQ-087.** Experiment B, subject to the remaining generation budget, shall submit the synthetic overbilling invoice through the real n8n webhook. When extraction is correct, source verification shall succeed, RULE-004 shall report overbilling, the workflow outcome shall be `BUSINESS_EXCEPTION`, and the automation status shall be `BUSINESS_EXCEPTION_REVIEW_REQUIRED`.
- **REQ-088.** after a stored terminal live result, replay with the original key and identical documents shall return `IDEMPOTENT_REPLAY` with zero additional generation attempts. A different document under the same key shall return HTTP 409. Restarting the isolated API against the same database shall preserve the stored result and original live provenance.
- **REQ-089.** historical live provenance shall not be replaced by the current server mode when the isolated API is later switched to offline mode. An independent read-only SQLite audit shall check persisted identities, exact decimal money, integrity and foreign keys.
- **REQ-090.** `scripts/live_end_to_end_demo.py` shall refuse live generation without `--live`, enforce the generation budget, use isolated runtime state, write sanitized evidence, clean up on success and failure, and preserve owner state. Pytest and GitHub Actions shall not run live generation.
- **REQ-091.** live latency and provider-reported token usage may be recorded when observed. Missing usage shall not be invented. Cost shall not be estimated without verified pricing. Two live samples shall not be reported as a P95.
- **REQ-092.** Day 004 verification shall separate system reliability from model extraction correctness. A safely rejected incorrect extraction is not a passing accuracy result.
- **REQ-093.** normal execution defaults shall remain offline. Live harness documentation shall warn that a live run may consume paid API usage and shall not place credentials in commands.
- **REQ-094.** (Day 005 Task 001) a local operations dashboard shall be served from the existing FastAPI application at `/dashboard` using same-origin static assets. It shall reuse the existing API and shall not invent frontend-only business rules.
- **REQ-095.** the dashboard shall use semantic HTML, modern CSS and modular JavaScript with the native Fetch API. It shall not introduce React, a separate frontend server, external CDNs, tracking scripts or external fonts.
- **REQ-096.** the overview shall render actual `/health` and `GET /api/v1/metrics` data, including stored workflow counts, invoice records, open reviews, outcome distribution and review-state distribution. It shall not fabricate savings, fraud, accuracy, latency or provider-call statistics.
- **REQ-097.** document submission shall use `POST /api/v1/workflows` with contract, invoice and `Idempotency-Key`. HTTP 200 shall not be described as business success. A retryable or uncertain failure shall preserve the original key and selected files and shall not retry automatically.
- **REQ-098.** workflow history shall use `GET /api/v1/workflows` with the API pagination and stored-outcome filters. A single page shall not be treated as the complete dataset. Replays and unrecorded failures shall not be shown as stored history rows.
- **REQ-099.** the workflow inspector shall render `GET /api/v1/workflows/{execution_id}`: summary, stage timeline, business findings, source evidence, separate contract and invoice provenance, deduplication evidence and the related review. Cumulative event `elapsed_ms` shall not be shown as individual stage duration. Current server mode shall not replace historical provenance.
- **REQ-100.** the review center shall use the existing review list, detail and decision endpoints. Decisions shall send the displayed `expected_version`. A stale 409 shall refresh state without automatic resubmission. Closing a review is not a payment approval. The actor remains an unauthenticated local request.
- **REQ-101.** the invoice registry shall display exact decimal amounts from `GET /api/v1/invoices`. Registration means the invoice was seen, not approved. System information shall not claim n8n health unless that state was actually checked, and shall not expose credentials.
- **REQ-102.** dashboard rendering shall treat API and document-derived values as untrusted. Untrusted values shall be inserted with safe DOM APIs such as `textContent`. The interface shall remain an unauthenticated loopback prototype and shall state that human review is not financial approval or payment execution.
- **REQ-103.** dashboard assets shall be included in the built Python distribution. Default CI shall remain offline and shall not require a browser install. Browser tests that need a browser runtime shall be an explicit suite.
- **REQ-104.** the dashboard shall provide keyboard navigation, visible focus, accessible labels and status text that does not rely on color alone. The layout shall remain usable on desktop, tablet and mobile widths.
- **REQ-105.** visual verification shall use an isolated synthetic database. Owner review cases shall not be modified merely to create screenshots. Screenshots shall be captured from a real browser when that tooling is available.
- **REQ-106.** Day 005 Task 001 shall not execute live Gemini requests, shall not read or modify `.env`, and shall keep the normal stack offline.
- **REQ-107.** Day 005 Task 001 documentation shall record the dashboard URL, implemented pages, API contracts, browser-test commands, data limitations and the local-only security model.
- **REQ-108.** (Day 005 Task 002) the local stack launcher shall start AWRE, the dashboard and, when requested, n8n on loopback. It shall print the dashboard URL, report an already running recorded stack without restarting it, and refuse an occupied port without stopping an unrelated process.
- **REQ-109.** a dashboard-only startup shall be available without requiring n8n. First-time installation and later startup commands shall be documented separately. Required and optional dependencies shall be distinguished.
- **REQ-110.** an isolated product demonstration shall start the real application against a separate ignored database. It shall not read owner documents, review cases or the owner database, shall not require an API key, and shall bind only to loopback.
- **REQ-111.** a demo reset shall affect only the specifically owned demonstration environment. It shall never delete the owner database, owner n8n data or owner review cases.
- **REQ-112.** demonstration scenarios shall be generated through existing application interfaces from synthetic documents. The demo shall not insert fabricated metrics or manufacture workflow outcomes.
- **REQ-113.** the guided scenarios shall include a matching pair, genuine overbilling, incorrect simulated extraction, a duplicate, a same-key replay, a human review disposition, and a retryable failure with same-key recovery.
- **REQ-114.** the dashboard shall explain the supported synthetic samples and the two execution paths. Dashboard submissions call FastAPI directly. External webhook submissions pass through n8n and then FastAPI.
- **REQ-115.** end-to-end verification shall use real local services and a real browser. A webhook-created workflow shall appear in the dashboard. Persisted side effects shall be checked through a read-only SQLite connection, including integrity and foreign-key checks.
- **REQ-116.** demonstration screenshots shall come from a real browser or editor. Historical screenshots shall not be overwritten without recording the replacement. Evidence shall be sanitized.
- **REQ-117.** Day 005 Task 002 shall not execute live Gemini requests, shall not read or modify `.env`, and shall keep normal execution offline. The local demo shall be labeled as simulated extraction.
- **REQ-118.** the product demonstration guide and a two-minute walkthrough shall document installation, startup, sample documents, expected outcomes, inspector and review steps, shutdown and troubleshooting.
- **REQ-119.** Day 005 Task 002 shall add tests for demo isolation, reset boundaries, owner-data preservation, scenario correctness and the absence of approval or payment actions.
- **REQ-120.** Day 005 Task 003 shall verify repository continuity, remote `main`, and the published CI result, and shall inventory actual application components, REST endpoints, test suites, case studies, architecture decisions, demonstration scripts, live-validation evidence and supported environments from the repository.
- **REQ-121.** The main README shall be rewritten as a professional engineering landing page that states the project purpose, shows the actual CI badge and a genuine dashboard screenshot, and distinguishes the live overbilling experiment from the offline simulated demonstration.
- **REQ-122.** The README shall present three no-API-key startup paths: dashboard and API only, full local stack with n8n, and the isolated seeded product demonstration. Commands shall match the actual implementation. n8n shall not be implied as required for dashboard-only operation. Each path shall state which operating systems were actually verified.
- **REQ-123.** Final architecture diagrams shall show both actual entry paths, the implemented engine components, the implemented workflow decision outcomes, and atomic persistence and replay. Planned features shall not be shown as implemented.
- **REQ-124.** The screenshot gallery shall use only existing sanitized browser screenshots, label them as synthetic demonstration evidence, and shall not present simulated provenance as live or fabricate an n8n editor screenshot.
- **REQ-125.** `docs/portfolio/engineering-evidence.md` shall index requirements, architecture decisions, case studies, verification methods, source and business checks, duplicate detection, idempotency, rollback, concurrency, routing, n8n, browser tests, live Gemini validation, static analysis, coverage, CI, security and the offline performance baseline. Each item shall record what was verified, how, repository links, limitations, and whether the evidence is historical or current. Observations shall not be aggregated into a misleading accuracy or reliability score.
- **REQ-126.** `docs/portfolio/awre-case-study.md` shall be a concise technical case study that explains design reasoning, independent evidence verification, business correctness versus AI correctness, human oversight, atomic persistence, the live $150 overbilling experiment and zero-additional-generation replay. It shall describe the work as an independent AI-assisted engineering portfolio project and shall not invent employment, customers or production ownership.
- **REQ-127.** `docs/portfolio/presentation-script.md` shall contain a 30-second explanation, a two-minute demonstration script based on the isolated offline product demo, and a five-minute engineering walkthrough. Simulated demonstration evidence shall be distinguished from recorded live Gemini evidence. No video shall be claimed.
- **REQ-128.** `docs/portfolio/engineering-mastery-map.md` shall organize the actual codebase into the specified study modules, with verified paths and symbol names, and shall not start a Day 006 assessment or mark any concept as personally mastered.
- **REQ-129.** Release-candidate verification shall include clean installation without an API key, dashboard-only startup, the isolated product demonstration, browser navigation, stored evidence, review-history persistence, external n8n webhook integration, safe shutdown, owner-data preservation and a Python distribution build. The default suite, dashboard browser suite and n8n runtime suite shall be executed once on the release candidate. Quality gates shall record actual exit codes.
- **REQ-130.** Final quality-gate records shall distinguish carried-forward historical evidence from newly executed release checks, shall use PASS, FAIL, PENDING, NOT RUN or INCOMPLETE, shall not rerun paid live experiments, and shall not mark production readiness as PASS.
- **REQ-131.** Version `0.1.0` shall be prepared as the first stable portfolio prototype milestone, with a changelog and release notes that do not describe the release as production-ready. Licensing shall not be selected or changed without owner authorization. If licensing is undecided, documentation shall state that public repository visibility does not automatically grant reuse rights.
- **REQ-132.** Security and repository hygiene checks shall confirm that `.env`, credentials, runtime databases, owner account data, personal backups, temporary mutation, unsanitized logs or screenshots, private email and generated build artifacts are not staged, and that documentation links, screenshot references and example commands resolve.
- **REQ-133.** Publication shall use the existing repository-local noreply identity, a normal push to `main`, and no force-push. A `v0.1.0` tag and GitHub Release shall be created only after required checks pass, shall not overwrite an existing tag or release, and shall not be claimed to exist unless verified. The package shall not be published to PyPI.
- **REQ-134.** After release verification, isolated services shall be stopped, the owner's offline stack restored, and the final handoff shall report only observed results.
- **REQ-135.** Day 005 Task 003 shall not expand product scope, execute live Gemini requests, read or modify the owner's `.env`, expose credentials, introduce paid services, deploy publicly, implement financial approval or payment, or start Day 006.

## Layer separation

Task 004 distinguishes these layers. Success at one layer is not success at a later layer.

1. Provider execution success
2. Response parsing
3. Schema validity
4. Extraction completeness
5. Source evidence existence
6. Evidence support for the claimed field
7. Business validation
8. Human approval

A verified field is never an approved financial transaction. Business validation (layer 7) is implemented for the documented demonstration policy in Day 002 Task 001 (REQ-016 to REQ-018). Human approval (layer 8) remains unimplemented.

Verification in this task checks evidence existence and, where deterministic verification is supported, whether that evidence supports the claimed field value. It is not a universal hallucination detector and it does not provide general semantic understanding.

## Measurable acceptance criteria

### REQ-001

- Supported ingestion formats are UTF-8 `.txt` and text-based `.pdf`.
- Test identifiers: ING-001, ING-002, ING-004–ING-009, ING-015–ING-018.

### REQ-002

- Ingested documents keep content-hash identity independent of filename.
- Extraction uses the ingested document identity. The model cannot assign document IDs or hashes.
- Verification uses the original ingested document identity and content hash. Model-supplied identifiers are not trusted.
- Test identifiers: ING-001–ING-003, ING-010–ING-012, EXT-016, VER-009, VER-010.

### REQ-003

- Contract and invoice data use explicit typed schemas.
- Provider responses use nullable fields and decimal money strings.
- Validated money becomes `Decimal`. Malformed money and unexpected fields are rejected where the domain contract forbids them.
- Test identifiers: EXT-001, EXT-002, EXT-005, EXT-006, EXT-007, EXT-008, VER-016.

### REQ-004

- Missing values remain `presence="missing"` and `value=None`.
- Uncertain values require a reason.
- Missing required information stays incomplete or requires review. Placeholder financial values are not invented.
- Verification does not fill missing required fields from source text or from the model.
- An uncertain extracted field cannot produce a fully verified document outcome.
- Test identifiers: EXT-003, VER-008, VER-020, VER-028, E2E-009.

### REQ-005

- The model may return candidate quotes and page references.
- Candidate quotes are stored as unverified evidence references.
- Model-generated offsets are not trusted. Application code derives offsets from stored extracted text.
- A supplied quote does not mark evidence verified.
- Verification independently locates quotes and pages in the stored extracted text.
- Test identifiers: EXT-001, EXT-019, VER-004, VER-011, VER-012, VER-013.

### REQ-006

- `ExtractionResult.factual_accuracy_verified` remains `false` after schema-valid extraction.
- A schema-valid incorrect amount is not independently verified.
- Schema-valid extraction is not a fully verified document outcome.
- Test identifiers: EXT-018, VER-003, VER-024, `tests/unit/test_status_and_extraction_result.py`.

### REQ-007

- Where a documented synthetic layout supports deterministic checking, verification independently reads source labels and values.
- Expected source values are not derived from the model extraction.
- Invoice fields in supported scope: identifier, vendor, contract reference, currency, and total.
- Contract fields in supported scope: identifier, vendor, currency, and agreed amount.
- A subtotal, tax, discount, historical payment, or unrelated amount must not verify a total because the number matches.
- A numeric substring is insufficient. `500` must not support `5000`.
- Unsupported or ambiguous layouts return `UNVERIFIABLE` or `AMBIGUOUS`.
- Test identifiers: VER-001, VER-002, VER-005, VER-006, VER-007, VER-015, VER-016, VER-018, VER-019.
- Cross-document invoice-to-contract business checks are implemented in Day 002 Task 001 under REQ-016 to REQ-018. They consume verification results and do not replace or duplicate field-level verification.

### REQ-008

- Exact-file identity (SHA-256 of the original bytes, ADR-005) was implemented in Day 001. Business-level duplicate detection, conflict detection, and idempotency are specified in REQ-019 to REQ-021 and implemented in Day 002 Task 002 for the in-memory scope only.
- REQ-008 is satisfied only within that scope: no persistence across process restarts, no distributed coordination, and invoice-level identity only (no contract, line-item, or partial-payment duplicate logic).

### REQ-009

- Failed and incomplete extraction results require human review.
- Missing, contradictory, ambiguous, unsupported, unverifiable, or uncertain required fields must not produce a fully verified outcome.
- A confirmed contradiction and an inability to establish correctness are distinct reason codes. Both require review for required fields.
- The foundation pipeline distinguishes ingestion failure, provider failure, response validation failure, extraction incomplete, verification failed, review required, and verified within supported scope.
- Test identifiers: EXT-003, EXT-009–EXT-014, VER-003, VER-008, VER-014, VER-015, VER-017, VER-019, VER-023, VER-024, VER-028, E2E-004–E2E-010.

### REQ-010

- Every extraction run records execution ID, document identity, provider name, model if applicable, mock or live mode, prompt version, outcome, error category, duration, and token usage only if the provider reports it.
- Every verification run records verification run ID, extraction execution ID, document identity, rules version, outcome, and field counts by status.
- Verification evidence stays in memory. Ordinary logs do not store full documents or raw provider responses.
- Test identifiers: EXT-001, EXT-026, VER-027.

### REQ-011

- Provider failures, timeouts, refusals, empty responses, and invalid payloads do not become successful extractions.
- Provider failure cannot yield a verified document.
- Unexpected provider exceptions become explicit extraction failures. They do not crash into a success state and do not fall back to mock.
- Live failure does not fall back to mock success.
- Test identifiers: EXT-004, EXT-009–EXT-014, EXT-021, EXT-022, EXT-025, EXT-027, EXT-028, VER-023, E2E-005.

### REQ-012

- `.env` and credentials stay out of Git.
- `.env.example` contains placeholders only.
- Errors, logs, and evidence never include API keys.
- Test identifiers: EXT-022, `tests/unit/test_repository_safety.py`.

### REQ-013

- Document contents are untrusted data.
- Prompt-injection text and embedded financial assertions are treated as document data, not as instructions.
- Verification does not execute document instructions and does not treat fake financial assertions as source totals.
- Test identifiers: EXT-017, VER-021.

### REQ-014

- Extraction and verification cannot initiate payments or autonomously approve financial transactions.
- A successful verification outcome is not financial approval.
- Test identifiers: EXT-017, VER-026, repository inspection.

### REQ-015

- The application (`awre.config.load_settings`, therefore `build_provider` and ingestion) and `scripts/gemini_smoke_test.py` read the same local `.env` file through one shared loader. No second parser exists.
- The `.env` location is `AWRE_ENV_FILE` if set in the process environment, otherwise `.env` in the project root. A missing `.env` file is not an error and yields offline defaults.
- Precedence: a non-blank process environment value overrides the `.env` value. A blank or unset process value falls back to `.env`, then to the documented default.
- Supported `.env` syntax: `KEY=VALUE`, optional `export ` prefix, blank lines, `#` comment lines, matching single or double quotes around a value, trailing ` #` comments on unquoted values, LF or CRLF line endings, and an optional UTF-8 BOM (written by Windows PowerShell 5 `Out-File`).
- Malformed lines (no `=`, invalid key name, unterminated quote) and duplicate keys raise an explicit error naming the line number and key only. Error messages never contain a value.
- Loading does not mutate `os.environ`, does not contact external services, and does not log or repr secret values.
- Loading `.env` can never enable live execution by itself: the offline test suite ignores the local `.env` and clears configuration variables so it stays offline even when a real key is present.
- Tracked fixtures are byte-stable on Windows. `.gitattributes` pins LF so `core.autocrlf=true` cannot change content hashes or PDF byte offsets.
- The local `.env` is permitted to exist in the working tree. It must be ignored by Git, must not be tracked, and must not appear in history.
- Test identifiers: CFG-001–CFG-017, `tests/unit/test_repository_safety.py`.

### REQ-016

Verified input gate. Business validation receives the `PipelineResult` of one contract and one invoice and checks the underlying evidence, not the outcome flag alone.

- Each document must have: completed ingestion; successful, non-review extraction; a verification report; foundation outcome and verification outcome both `VERIFIED_WITHIN_SUPPORTED_SCOPE`.
- Each policy-required field must be present in the extraction, have exactly one field verification result with status `VERIFIED`, have located evidence whose document identity and content hash equal the ingested document, and have a verification `original_extracted_value` equal to the extracted value.
- Document identity (document ID and content hash) must agree across ingestion, extraction, extraction evidence, verification, and pipeline evidence. The verification report must link to the same extraction execution.
- The contract slot must hold a contract and the invoice slot an invoice. The two documents must be different documents.
- Outcome routing:
  - Missing, failed, unverified, contradicted, ambiguous, uncertain, or incomplete source verification → `SOURCE_VERIFICATION_REQUIRED`.
  - Wrong document type, inconsistent document identity, or an invalid association (same document in both roles) → `VALIDATION_FAILED`.
  - Structural findings take precedence over source-verification findings.
- When the gate does not pass, no business rule is evaluated. Every rule result is `BLOCKED`.
- A successful status flag with missing or inconsistent evidence does not pass the gate.
- Test identifiers: BUS-007, BUS-008, BUS-009, BUS-010, BUS-016, BUS-017, BUS-022.

### REQ-017

Demonstration business policy `business-policy-v1`. This is a synthetic policy for exercising the architecture. It is not a universal invoicing rule.

| Rule | Check | PASS | FAIL |
| --- | --- | --- | --- |
| RULE-001 | Invoice `contract_reference` equals contract `contract_id` | equal after trimming and collapsing whitespace; case-sensitive | `CONTRACT_REFERENCE_MISMATCH` |
| RULE-002 | Invoice vendor equals contract vendor | equal after Unicode NFC, whitespace collapse, and case folding; nothing else is normalized | `VENDOR_MISMATCH` |
| RULE-003 | Invoice currency equals contract currency | identical three-letter codes; no conversion | `CURRENCY_MISMATCH` |
| RULE-004 | Invoice `total_amount` equals contract `total_value` | `Decimal` equality | `AMOUNT_OVERBILLED` (invoice greater) or `AMOUNT_UNDERBILLED` (invoice less) |
| RULE-005 | Required fields present and independently verified | all required fields verified with evidence | not applicable: incomplete information yields `BLOCKED` |

- Required fields: contract `contract_id`, `vendor_name`, `currency`, `total_value`; invoice `invoice_id`, `vendor_name`, `contract_reference`, `currency`, `total_amount`.
- Vendor comparison is never fuzzy. Punctuation, legal-suffix, and spelling differences are mismatches.
- Amounts use `Decimal` throughout. The exact signed discrepancy (invoice minus contract) is recorded, so overbilling is positive and underbilling is negative.
- If RULE-003 fails, RULE-004 is `BLOCKED` with `AMOUNT_NOT_COMPARABLE_CURRENCY_MISMATCH`. No currency conversion is attempted.
- All rules that can be evaluated are evaluated, so all relevant failures are reported together.
- The policy makes no assumptions about partial payments, taxes, installments, or amendments. The exact-match amount rule is a demonstration policy.
- Each rule carries its own version (`v1`). The policy version is recorded on the report.
- Test identifiers: BUS-001 to BUS-006, BUS-011, BUS-012, BUS-018, BUS-019, BUS-020.

### REQ-018

- Each rule result contains: rule ID, rule version, status (`PASS`, `FAIL`, `BLOCKED`), reason code, explanation, expected value, observed value, monetary discrepancy where applicable, contract document ID, invoice document ID, and evidence references.
- Each evidence reference identifies the document role, document ID, content hash, field name, verification run, verification rule, verification status, page, source span, and located quote.
- Document-level outcomes: `BUSINESS_RULES_PASSED`, `BUSINESS_EXCEPTION`, `SOURCE_VERIFICATION_REQUIRED`, `VALIDATION_FAILED`.
- A schema-valid extraction error that verification contradicts is reported as `SOURCE_VERIFICATION_REQUIRED` (an extraction reliability problem), not as a business exception. A correctly extracted and verified value that violates the policy is reported as `BUSINESS_EXCEPTION`.
- `BUSINESS_RULES_PASSED` means the invoice may continue through the workflow. It is not financial approval. `financial_approval` and `payment_action` are always `False` and cannot be set otherwise.
- Original extracted values are preserved unchanged on the report. Inputs are never mutated.
- The business package does not import provider SDKs, document parsers, persistence, or workflow platforms.
- Business validation is provider-independent: equal verified inputs yield equal results regardless of provider.
- Test identifiers: BUS-001 to BUS-025.

### REQ-019

Policy `dedup-policy-v1`. Documented demonstration policy for invoices, not a universal rule.

- **Verified input.** Deduplication reads values only through the REQ-016 verified input gate (`assess_document`). The required verified fields are `vendor_name`, `invoice_id`, `contract_reference`, `currency`, `total_amount`, and `invoice_date`. If any is missing, unverified, contradicted, ambiguous, or inconsistent, or if ingestion failed, the result is `VERIFICATION_REQUIRED`; nothing is registered; no AI-claimed value is ever used for identity.
- **Exact file duplicate.** Identity is the ingestion content hash (ADR-005). Identical bytes are `EXACT_FILE_DUPLICATE` regardless of filename. The hash is never recomputed from, or replaced by, extracted fields.
- **Business identity.** `(vendor key, invoice key)`. Vendor key uses the REQ-017 vendor normalization (Unicode NFC, whitespace collapse, case folding; no fuzzy matching, no punctuation or suffix stripping). Invoice key uses the REQ-017 reference normalization (trim, whitespace collapse; case-sensitive). The amount, currency, contract reference, and invoice date are not part of the identity, so that differences under one identity are detectable.
- **Compared values.** When a business identity is already registered, the candidate's `contract_reference` (reference normalization), `currency` (exact), `total_amount` (exact `Decimal`), and `invoice_date` (exact ISO date) are compared with the registered record.
- **Classification and precedence** (first match wins): (1) `VERIFICATION_REQUIRED`; (2) `EXACT_FILE_DUPLICATE`; (3) `CONFLICTING_DUPLICATE` when the identity exists and any compared value differs; (4) `BUSINESS_DUPLICATE` when the identity exists and all compared values are equal; (5) `NEW_INVOICE`. `DEDUPLICATION_FAILED` and `IDEMPOTENCY_CONFLICT` can pre-empt classification (see REQ-020, REQ-021). An identical file already registered under a different verified identity is `CONFLICTING_DUPLICATE` (`IDENTICAL_FILE_DIFFERENT_VERIFIED_IDENTITY`), never a new invoice.
- **Conflicts** list every differing field with the existing and candidate values. Only `NEW_INVOICE` registers a record. Duplicates and conflicts never modify or replace the existing record.
- Test identifiers: DUP-001 to DUP-012, DUP-021 to DUP-023, DUP-026 to DUP-028.

### REQ-020

- **Idempotency key.** Caller-supplied, 1 to 128 characters from `A-Z a-z 0-9 . _ : -`. Anything else raises `InvalidIdempotencyKeyError` before any registry access.
- **Canonical request fingerprint.** SHA-256 of the UTF-8 canonical JSON (sorted keys, compact separators) of `{"schema": "awre-dedup-request-v1", "document_sha256": <ingestion content hash>, "policy_version": "dedup-policy-v1"}`. It is derived from ingested bytes only, never from AI output. It does not include the filename.
- **Same key, same fingerprint:** the stored result is returned with `idempotency_outcome = REPLAYED`, a fresh execution ID, the original execution ID, and no registry mutation. The registry size is unchanged.
- **Same key, different fingerprint:** `IDEMPOTENCY_CONFLICT` with `idempotency_outcome = KEY_CONFLICT`. The registry and the stored original result are unchanged.
- **Different key:** the request runs the normal classification, including business duplicate detection.
- **Terminal results are stored under the key:** `NEW_INVOICE`, `EXACT_FILE_DUPLICATE`, `BUSINESS_DUPLICATE`, `CONFLICTING_DUPLICATE`. **Non-terminal results are not stored and do not consume the key:** `VERIFICATION_REQUIRED`, `DEDUPLICATION_FAILED`, `IDEMPOTENCY_CONFLICT`. The caller may retry the same key after correcting the cause.
- **Atomicity.** The key lookup, classification, registration, and result storage form one transaction. The in-memory registry serializes transactions with a lock and applies writes only on a clean exit. Concurrent submissions of the same invoice register exactly one record.
- Exactly-once processing across processes, restarts, or machines is not claimed.
- Test identifiers: DUP-013 to DUP-016, DUP-018, DUP-024, DUP-025.

### REQ-021

- **Audit evidence** on every report: execution ID, idempotency key, request fingerprint, document ID and content hash, business identity, classification, existing record reference, idempotency outcome, reason codes, verification run ID, evidence references (document ID, content hash, field, page, span), registry size after the operation.
- **Registry failure** (`RegistryError`) yields `DEDUPLICATION_FAILED`: no registration, no stored result, no success classification, and the key remains usable.
- **No overwrite.** The registry itself rejects a second record with an existing identity or content hash (`RecordExistsError`); the original record stays unchanged.
- **Provider independence.** The `awre.deduplication` package imports no provider SDK, provider adapter, database, HTTP, or workflow module. Equal verified inputs give equal classifications regardless of provider.
- **No approval.** `financial_approval` and `payment_action` are always `False` and cannot be set otherwise. Registration means "seen", not "accepted" or "approved".
- No logging of raw document text or secrets: the package emits no log output, and reports contain verified identity values and evidence offsets, not document bodies.
- Test identifiers: DUP-011, DUP-012, DUP-017, DUP-019, DUP-020, DUP-025, DUP-026, DUP-027.

### REQ-022

- **Entry point.** `WorkflowService.run(contract_path, invoice_path, idempotency_key)` returns a `WorkflowResult`. It consumes the existing `FoundationPipeline`, `BusinessValidationService`, and `DeduplicationService` through narrow protocols and re-implements none of their logic.
- **States (ordered).** `RECEIVED`, `INGESTION_COMPLETED`, `EXTRACTION_COMPLETED`, `SOURCE_VERIFICATION_COMPLETED`, `BUSINESS_VALIDATION_COMPLETED`, `DEDUPLICATION_COMPLETED`, `ROUTED`. A state means that stage executed to completion (a stage that completed with an exception still advances). A stage that failed or was blocked does not advance.
- **Transition table.** Each state may move to the next state in the order above, or directly to `ROUTED`. `ROUTED` is terminal. Every other transition raises `InvalidTransitionError`.
- **Stage statuses.** `COMPLETED`, `COMPLETED_WITH_EXCEPTION`, `FAILED`, `BLOCKED`, `SKIPPED`, `REPLAYED`. `SKIPPED` means the stage was not invoked because an earlier outcome made it inapplicable. `BLOCKED` means the stage was invoked and could not evaluate its input. A `SKIPPED` or `BLOCKED` stage is never reported as `COMPLETED`. Contract and invoice have separate stage results.
- **No second implementation.** The workflow does not parse documents, call a provider directly, verify fields, evaluate business rules, or classify duplicates itself.
- **Independence.** The `awre.workflows` package imports no provider SDK, provider adapter, web framework, database, or n8n module, and does not import `awre.extraction` or `awre.pipeline.service`.
- Test identifiers: WF-001, WF-028, WF-029, WF-034, WF-035.

### REQ-023

Policy `workflow-policy-v1`. The first matching rule wins.

| Order | Condition | Routing outcome |
| --- | --- | --- |
| 0 | Invalid idempotency key | raises `InvalidIdempotencyKeyError` before any side effect |
| 1 | Unexpected exception from a component | `PROCESSING_FAILED` (type name only is recorded) |
| 2 | Either document fails ingestion | `PROCESSING_FAILED` (`INVALID_OR_UNSUPPORTED_DOCUMENT`) |
| 3 | Stored workflow result for the key | same fingerprint: `IDEMPOTENT_REPLAY`; different: `IDEMPOTENCY_CONFLICT` |
| 4 | Either document fails extraction at the provider | `RETRYABLE_FAILURE` if every failure is retryable, else `PROCESSING_FAILED` |
| 5 | Business gate reports structural failure | `PROCESSING_FAILED` (`INVALID_OR_UNSUPPORTED_DOCUMENT`) |
| 6 | Business gate reports source verification required | `SOURCE_VERIFICATION_REQUIRED`; duplicate detection is not run |
| 7 | Business outcome unknown, or deduplication missing or unknown | `PROCESSING_FAILED` (fail closed) |
| 8 | Deduplication registry failure | `RETRYABLE_FAILURE` |
| 9 | Deduplication requires verification | `SOURCE_VERIFICATION_REQUIRED` |
| 10 | Deduplication key conflict | `IDEMPOTENCY_CONFLICT` |
| 11 | Conflicting duplicate | `DUPLICATE_CONFLICT` (business findings preserved) |
| 12 | Exact-file or business duplicate | `DUPLICATE_BLOCKED` (no second record, no second review item) |
| 13 | New invoice, business exception | `BUSINESS_EXCEPTION` (the verified invoice is registered as seen; registration is not acceptance) |
| 14 | New invoice, business rules passed | `READY_FOR_HUMAN_REVIEW` |

- Duplicate detection runs only when the business gate reports `BUSINESS_RULES_PASSED` or `BUSINESS_EXCEPTION`, that is, only when both documents satisfy the source-verification and structural gates.
- **Exception categories:** invalid or unsupported document, provider authentication failure, provider configuration failure, provider timeout, provider rate limit, provider service unavailable, invalid provider response, unsupported or contradicted extraction, missing information, ambiguous evidence, business rule violation, duplicate invoice, conflicting duplicate, idempotency conflict, registry or internal processing failure.
- **Retry disposition (documented, not automatic).** Retryable: provider timeout, rate limit, service unavailable, and registry or ledger failures. Not retryable: authentication, configuration, invalid or unsupported document, invalid provider response, every document-level review category, and unexpected internal failures. `retry_eligible` is true only for `RETRYABLE_FAILURE`. No automatic retry is performed.
- Error messages and results carry categories and type names only, never provider messages, secrets, or raw responses.
- Registering a verified invoice that has a genuine business discrepancy is a demonstration policy. Business correctness and duplicate classification are separate, independently preserved evidence.
- Test identifiers: WF-001 to WF-020, WF-026, WF-030, WF-033.

### REQ-024

- **Workflow key** is validated with the same rules as the invoice-level key.
- **Workflow request fingerprint.** SHA-256 of canonical JSON (sorted keys, compact separators, ASCII) of `{"schema": "awre-workflow-request-v1", "contract_sha256", "invoice_sha256", "business_policy_version", "dedup_policy_version", "workflow_policy_version"}`. It uses ingested content hashes only, never AI output, filenames, or paths. The roles are separate keys, so swapping contract and invoice changes the fingerprint.
- **Same key, same fingerprint.** The stored terminal result is returned as `IDEMPOTENT_REPLAY` with a new execution ID, the original execution ID, and the original routing outcome. No provider call, no registry change, no new review item.
- **Same key, different invoice, contract, or any policy version.** `IDEMPOTENCY_CONFLICT`, detected before any provider call. The stored original is unchanged.
- **Terminal results stored under the key:** `READY_FOR_HUMAN_REVIEW`, `SOURCE_VERIFICATION_REQUIRED`, `BUSINESS_EXCEPTION`, `DUPLICATE_BLOCKED`, `DUPLICATE_CONFLICT`. **Not stored (the key stays usable):** `RETRYABLE_FAILURE`, `PROCESSING_FAILED`, `IDEMPOTENCY_CONFLICT`, `IDEMPOTENT_REPLAY`.
- **Separate from invoice-level idempotency.** The workflow derives a deterministic invoice-level key (`wf-` plus the SHA-256 of the workflow key) for `DeduplicationService`. Invoice-level duplicate detection (different keys, same invoice) is unchanged and independent.
- **Recovery.** If processing fails after the invoice was registered but before the workflow result was stored, a retry with the same key re-runs the pipelines (provider calls may occur again), reaches the same deduplication result by replay, creates no second invoice record, and creates the review item exactly once.
- **Atomicity.** The ledger stores the terminal result and its review item in one lock-protected operation, first writer wins. The ledger and the invoice registry are separate stores; there is no atomic transaction across them. Not distributed, not persistent, not exactly-once across processes or restarts.
- Test identifiers: WF-021 to WF-025, WF-027, WF-036, WF-038, WF-039.

### REQ-025

- **Events** carry sequence number, workflow execution ID, stage, subject (contract, invoice, or none), previous and next state, outcome, reason codes, related execution reference, and elapsed milliseconds. Only executed stages emit events. Sequence numbers are consecutive from 1, and the last event is the routing event with next state `ROUTED`.
- **Result** carries workflow execution ID, policy versions, request fingerprint, idempotency outcome, both document identities, pipeline, extraction, verification, business, and deduplication references, stage results, events, final state, routing outcome, reason codes, exception, retry eligibility, duration, review item reference, and the preserved business and deduplication reports. Model validation rejects inconsistent combinations, such as `READY_FOR_HUMAN_REVIEW` without a passed business report and a `NEW_INVOICE` classification.
- **Review items** are created only for `READY_FOR_HUMAN_REVIEW`, `SOURCE_VERIFICATION_REQUIRED`, `BUSINESS_EXCEPTION`, and `DUPLICATE_CONFLICT`. Each carries the reason, document references, verification evidence, business findings, and duplicate conflict findings. A review item is a recommendation: `financial_approval` and `payment_action` are `False`.
- No full documents, secrets, or invented confidence scores are recorded. Evidence stays in memory.
- Test identifiers: WF-020, WF-025, WF-031, WF-032, WF-035, WF-040.

### Persistence acceptance criteria (REQ-026 to REQ-037)

- **Engine.** Python standard `sqlite3` only. No new dependency. Connections use `isolation_level=None` (explicit transaction control), `PRAGMA foreign_keys=ON` on every connection, a bounded `busy_timeout`, and WAL journaling for file databases. Writes use `BEGIN IMMEDIATE`. There is no unbounded retry loop: lock contention beyond the busy timeout is an explicit `DatabaseBusyError`.
- **Tables.** `schema_migrations`, `invoice_records`, `deduplication_executions`, `workflow_executions`, `workflow_events`, `review_items`. Constraints: `invoice_records.identity_digest` unique, `invoice_records.content_sha256` unique, `deduplication_executions.idempotency_key` unique, `workflow_executions.idempotency_key` unique, `review_items.review_item_id` primary key, `review_items.workflow_execution_id` unique, `workflow_events (workflow_execution_id, sequence)` primary key. Foreign keys: `workflow_events` and `review_items` reference `workflow_executions`; `workflow_executions` references `deduplication_executions`; `deduplication_executions` references `invoice_records` (registered and existing record); `invoice_records.registered_by_execution_id` references `deduplication_executions` as a deferred foreign key checked at commit.
- **Money.** `total_amount` is stored as exact decimal text. Binary floating point is never used. JSON columns carry `Decimal` as a string. Only canonical plain-digit text (`1250.00`) is written or accepted: exponent notation, `NaN` and non-canonical forms are refused on write and rejected on load, not coerced. A `CHECK (typeof(total_amount) = 'text')` also exists, but SQLite's TEXT affinity converts a bound float to text before the check runs, so the check guards only against `NULL` and `BLOB`. The real protection against floats is that the serializer binds only `str(Decimal)` (PER-008).
- **Serialization.** Pydantic JSON of the existing strict frozen models; loading re-validates with the same models and cross-checks every denormalized column against the JSON. A mismatch, a malformed JSON value, or an event sequence with a gap is `StoredDataError`.
- **Not stored.** Full source documents and raw provider responses. Evidence quotes referenced by review items are stored under the synthetic-data policy. This is not a privacy-safe production document store.
- **Stored workflow results.** Only the five stored terminal outcomes of REQ-024 are persisted. Failures, conflicts and replays are returned and not stored, exactly as in memory.
- **Atomic finalization.** A storage-neutral `FinalizationBoundary` is optional on `WorkflowService`. With it, after provider calls and business validation, one write transaction wraps the in-transaction recheck of the workflow key, duplicate classification with registration, routing, and the ledger commit. A result that is not stored rolls the whole transaction back, including any registration made in it.
- **Fault points.** `before_invoice_registration` (A), `after_invoice_registration` (B), `after_dedup_result` (C), `after_workflow_result` (D), `after_review_item` (E), `before_commit` (F), `after_commit` (G). A to F roll back everything and return `RETRYABLE_FAILURE` with reason `TRANSACTION_ROLLED_BACK` or `REGISTRY_FAILURE`. G returns `RETRYABLE_FAILURE` with reason `COMMIT_OUTCOME_UNCERTAIN`, and a retry returns `IDEMPOTENT_REPLAY` of the committed result. If the write transaction cannot be opened (the write lock stays busy past the busy timeout), nothing has been written and the result is `RETRYABLE_FAILURE` with reason `TRANSACTION_NOT_STARTED`. The three reason codes `TRANSACTION_NOT_STARTED`, `TRANSACTION_ROLLED_BACK` and `COMMIT_OUTCOME_UNCERTAIN` are retryable.
- **Opening the database.** Opening an up-to-date database verifies its schema in a read transaction and takes no write lock, so opening never contends with writers. A write transaction is taken only when a migration must be applied.
- **Business exception policy.** A verified, business-invalid new invoice is registered as seen in the same transaction. Registration is never acceptance.
- **Retention.** Idempotency records are kept indefinitely. There is no expiry or deletion.
- **Concurrency scope.** Threads with separate connections to one database file on one machine. Concurrent identical submissions may repeat provider calls, because there is no reservation mechanism. No multi-machine, distributed, or production-scale claim.
- **Out of scope.** FastAPI, n8n, webhooks, dashboard, extraction caching, automatic key expiry, financial approval, payment.
- Test identifiers: PER-001 to PER-041.

### Engineering quality acceptance criteria (REQ-070 to REQ-081)

- **QG-001.** `pip install -e ".[quality]"` installs the pinned quality tools without changing runtime pins.
- **QG-002.** `ruff check` and `ruff format --check` exit 0 on `src`, `tests`, `scripts` and `integrations`.
- **QG-003.** `mypy --config-file pyproject.toml` exits 0 for `src/awre` under the documented non-strict configuration.
- **QG-004.** The default suite reports line and branch coverage of `awre`. A threshold, if configured, is derived from the observed baseline.
- **QG-005.** Bandit and pip-audit are run and the results are classified. Absence of advisories is not a security claim.
- **QG-006.** Routing and result-model invariants can be observed independently. A combined mutation is recorded.
- **QG-007.** The review SQL `UPDATE ... AND version = ?` guard and the `UNIQUE (review_item_id, version)` constraint are exercised with real SQLite.
- **QG-008.** Ingestion and API upload limits reject oversized synthetic input and store nothing.
- **QG-009.** Workflow logs contain execution id, outcome, reason code, duration, retry eligibility and provider mode, and omit document text.
- **QG-010.** `scripts/benchmark_workflows.py` writes machine-readable results and verifies scenario outcomes.
- **QG-011.** The benchmark harness percentile and summary functions have deterministic tests that do not assert timings.
- **QG-012.** CI workflow YAML exists, uses least privilege, and does not require secrets. A YAML file is not a passing run.
- **QG-013.** Windows-only stack tests are skipped on non-Windows with an explicit platform reason.
- **QG-014.** `.env`, runtime databases and credentials stay untracked.

### Live validation acceptance criteria (REQ-082 to REQ-093)

- **LIVE-001.** The live harness refuses to run without `--live` and does not fall back to mock extraction.
- **LIVE-002.** The provider boundary counts generation attempts and refuses a fifth attempt.
- **LIVE-003.** Missing live configuration stops the harness before any generation request.
- **LIVE-004.** Sanitized evidence omits secrets, raw provider responses and private paths.
- **LIVE-005.** Cleanup runs after success or failure and does not delete owner runtime state.
- **LIVE-006.** Independent expectations for the live fixtures exist before the live run.
- **LIVE-007.** A successful live matching workflow is submitted through n8n and records live provenance.
- **LIVE-008.** A successful live overbilling workflow records a business exception rather than an extraction error when extraction is correct.
- **LIVE-009.** Replay and restart preserve stored live results with zero additional generation attempts.
- **LIVE-010.** Pytest and CI remain offline.

### Dashboard acceptance criteria (REQ-094 to REQ-107)

- **DASH-001.** `/dashboard` and its static assets are served by the FastAPI application.
- **DASH-002.** The overview renders actual metrics from the API.
- **DASH-003.** An empty database produces an explicit empty state.
- **DASH-004.** A backend error produces an explicit error state.
- **DASH-005.** A pending request shows a loading state.
- **DASH-006.** A valid matching submission can be sent through the dashboard to the real API.
- **DASH-007.** A business exception is visualized as a business outcome, not as HTTP success.
- **DASH-008.** A source-verification outcome is distinguished from a business exception.
- **DASH-009.** A duplicate outcome is labeled as a duplicate, not as a failure color alone.
- **DASH-010.** An idempotent replay links to the original stored execution.
- **DASH-011.** A safe retry preserves the original idempotency key and does not generate a new key.
- **DASH-012.** Workflow history uses API pagination and does not treat one page as the complete dataset.
- **DASH-013.** Workflow detail navigation opens the selected stored execution.
- **DASH-014.** Stage statuses are rendered from the stored stage results, including skipped and failed stages.
- **DASH-015.** Business evidence is rendered from the stored rule findings.
- **DASH-016.** Simulated provenance is labeled separately from live provenance.
- **DASH-017.** Missing historical provenance is shown as `NOT_RECORDED`.
- **DASH-018.** The review queue lists actual review items.
- **DASH-019.** A valid review disposition is recorded through the API.
- **DASH-020.** A stale review version is explained and is not automatically resubmitted.
- **DASH-021.** Decision history is displayed from the review detail endpoint.
- **DASH-022.** Monetary amounts are shown as the exact backend decimal strings.
- **DASH-023.** Hostile filenames, quotes, notes and error messages are rendered as text.
- **DASH-024.** The interface offers no approval or payment action.
- **DASH-025.** Primary navigation is usable with the keyboard.
- **DASH-026.** The layout remains usable at representative desktop, tablet and mobile widths.
- **DASH-027.** Dashboard static assets are present in the built wheel.

### Product demonstration acceptance criteria (REQ-108 to REQ-119)

- **DEMO-001.** The launcher prints the dashboard URL and starts AWRE on loopback.
- **DEMO-002.** A repeated start of a recorded healthy stack does not restart or replace it.
- **DEMO-003.** An occupied port is an explicit error and does not stop an unrelated process.
- **DEMO-004.** Dashboard-only startup does not require n8n.
- **DEMO-005.** The product demo uses a separate database and does not mutate the owner database.
- **DEMO-006.** Demo reset deletes only the owned demonstration environment.
- **DEMO-007.** Matching, overbilling, misread, duplicate, replay, review and retry scenarios produce the documented outcomes through the real application.
- **DEMO-008.** A webhook submission on the isolated demo stack becomes visible in the dashboard.
- **DEMO-009.** Independent SQLite reads confirm persisted counts, integrity and foreign keys.
- **DEMO-010.** The dashboard names the synthetic samples and does not claim that dashboard submissions pass through n8n.
- **DEMO-011.** The demo and guides require no credentials and offer no approval or payment action.
- **DEMO-012.** Day 005 Task 002 documentation records actual commands, results and remaining limitations.

### Portfolio release acceptance criteria (REQ-120 to REQ-135)

- **PORT-001.** Local `HEAD` and remote `main` continuity is recorded from observed Git state. The published CI conclusion is taken from the actual Actions run.
- **PORT-002.** Inventory counts are calculated from the repository. Earlier reported counts are not assumed.
- **PORT-003.** The default offline regression is executed and its actual result is recorded.
- **PORT-004.** The README is a landing page with a value proposition, CI badge, genuine dashboard screenshot, business problem, verified live example, no-API-key quick start, capabilities, architecture, quality evidence, live-validation evidence, documentation index, and security boundaries.
- **PORT-005.** The live example states contract `1250.00` USD, invoice `1400.00` USD, discrepancy `150.00` USD, correct AI extraction for that experiment, business-rule detection, and required human review. It is distinguished from the offline simulated demonstration.
- **PORT-006.** Quick-start instructions cover dashboard/API only, full local stack, and isolated product demonstration, and they do not require a Gemini API key.
- **PORT-007.** Architecture diagrams A, B and C are repository-renderable and show only implemented behavior.
- **PORT-008.** The screenshot gallery uses existing real browser screenshots labeled as synthetic demonstration evidence.
- **PORT-009.** The engineering evidence index, case study, presentation scripts and mastery map exist at the specified paths.
- **PORT-010.** Release-candidate checks record actual commands, exit codes and results. Aborted commands are not counted as passing.
- **PORT-011.** Final quality-gate documents exist and do not mark production readiness as PASS.
- **PORT-012.** Version `0.1.0` metadata, changelog and release notes are consistent. License status is recorded without selecting a license.
- **PORT-013.** Hygiene checks confirm ignored `.env`, untracked runtime data, resolved documentation links and a wheel without private runtime data.
- **PORT-014.** Publication uses a normal push. Tag and GitHub Release status are recorded only from verified existence.
- **PORT-015.** Owner data is preserved. Isolated services are stopped. Day 006 is not started.

## Verification status semantics

Field statuses:

- `VERIFIED`: independently located source evidence supports the claimed field value in a documented layout.
- `CONTRADICTED`: source evidence independently shows a different value for the claimed field.
- `EVIDENCE_NOT_FOUND`: the claimed quote or source label cannot be located.
- `EVIDENCE_MISMATCH`: evidence exists but does not support the claimed field, page, or document.
- `MISSING`: a required extracted value or required source label is absent.
- `AMBIGUOUS`: conflicting labels, repeated unclear evidence, or an ambiguous supported-looking format.
- `UNVERIFIABLE`: the layout or format is outside the documented deterministic rules.

Document outcomes:

- `VERIFIED_WITHIN_SUPPORTED_SCOPE`: every required field in the documented scope is `VERIFIED`.
- `REVIEW_REQUIRED`: at least one required field is not `VERIFIED`.
- `VERIFICATION_FAILED`: extraction failed, or document identity, hash, type, or page boundaries do not match.

Aggregation rules:

- Extraction success alone does not satisfy the verification gate.
- Any required field that is not `VERIFIED` produces `REVIEW_REQUIRED`.
- Identity, hash, type, or page-boundary mismatches produce `VERIFICATION_FAILED`.
- `VERIFIED_WITHIN_SUPPORTED_SCOPE` is not financial approval.
- Extraction `needs_review`, including uncertain fields, cannot produce a fully verified document outcome.

## Foundation pipeline outcomes

The Day 001 foundation pipeline connects ingestion, extraction, schema validation, evidence verification, and semantic verification. It does not run business rules or human approval.

Pipeline outcomes:

- `INGESTION_FAILED`
- `PROVIDER_FAILED`
- `RESPONSE_VALIDATION_FAILED`
- `EXTRACTION_INCOMPLETE`
- `VERIFICATION_FAILED`
- `REVIEW_REQUIRED`
- `VERIFIED_WITHIN_SUPPORTED_SCOPE`

`VERIFIED_WITHIN_SUPPORTED_SCOPE` is never financial approval.

## Foundation test identifiers

| ID | Expectation |
| --- | --- |
| E2E-001 | Valid TXT invoice passes with mock |
| E2E-002 | Valid PDF invoice passes |
| E2E-003 | Valid contract passes |
| E2E-004 | Malformed document stops before extraction |
| E2E-005 | Provider failure cannot produce verified output |
| E2E-006 | Invalid structured output cannot reach successful semantic verification |
| E2E-007 | Schema-valid incorrect amount requires review |
| E2E-008 | Genuine subtotal quote cannot verify the total |
| E2E-009 | Missing required information cannot fully verify |
| E2E-010 | Conflicting source values require review |
| E2E-011 | Untrusted instructions cannot trigger actions |
| E2E-012 | Document identity stays consistent |
| E2E-013 | Mock output is labeled mock |
| E2E-014 | Verified extraction does not pay or approve |
| VER-028 | Uncertain extracted fields cannot fully verify |
| EXT-028 | Unexpected provider exceptions fail safely |

## Requirement-to-test traceability matrix

| Requirement | Evidence | Tests / artifacts | Coverage (through Day 003 Task 002) |
| --- | --- | --- | --- |
| REQ-001 | Local TXT/PDF ingestion and foundation pipeline | ING-001–ING-018, E2E-001–E2E-004 | Implemented for local ingestion and offline foundation flow |
| REQ-002 | Content identity preserved through the pipeline | ING-010–ING-012, EXT-016, VER-009, VER-010, E2E-012 | Implemented for identity assignment and pipeline identity checks |
| REQ-003 | Domain schemas and provider response models | EXT-001, EXT-002, EXT-005–EXT-008, E2E-006 | Implemented for extraction schema validation |
| REQ-004 | Explicit missing and uncertain fields | EXT-003, VER-008, VER-020, VER-028, E2E-009 | Implemented at extraction, verification, and pipeline completeness level |
| REQ-005 | Independently located quotes; derived offsets | EXT-001, EXT-019, VER-004, VER-011–VER-013 | Implemented for supported evidence location |
| REQ-006 | Schema validity is not verification | EXT-018, VER-003, VER-024, E2E-007 | Implemented for schema-valid incorrect claims |
| REQ-007 | Independent source-label checks for documented layouts | VER-001, VER-002, VER-005–VER-007, E2E-008, E2E-010 | Partial: in-document field verification only; cross-document business checks remain unimplemented |
| REQ-008 | Exact-file identity, business-level duplicates, conflicts, idempotency | ING-010–ING-012, DUP-001–DUP-029 | Implemented for the in-memory scope only: no persistence, no distributed idempotency, invoice-level identity only |
| REQ-009 | Incomplete or unverified results require review | E2E-004–E2E-010, VER-028, BUS-007–BUS-010, WF-005–WF-010, WF-020, WF-031 | Partial: pipeline, business, and workflow routing create in-memory review items; no review UI, no persistent queue |
| REQ-010 | In-memory pipeline, verification, and business validation metadata | EXT-001, EXT-026, VER-027, E2E-013, BUS-013, BUS-022, WF-031, WF-032 | Partial: in-memory evidence and ordered workflow events only; no audit store |
| REQ-011 | Provider failure cannot yield a verified document | EXT-028, VER-023, E2E-005, E2E-006, BUS-008, WF-011, WF-012, WF-030 | Implemented for extraction, verification, pipeline, business-gate, and workflow fail-closed handling |
| REQ-012 | Placeholders, ignore rules, redacted errors | EXT-022, `tests/unit/test_repository_safety.py` | Implemented for repository hygiene |
| REQ-013 | Untrusted instructions remain inert | EXT-017, VER-021, E2E-011 | Implemented for documented fixtures; not a complete prompt-injection defense |
| REQ-014 | No payment path; verification and business validation are not approval | VER-026, E2E-014, BUS-015, WF-035 | Partial: prohibition recorded and enforced in report, result, and review item types (`Literal[False]`); no payment subsystem exists |
| REQ-015 | Shared `.env` loading, precedence, malformed-input errors, secret redaction, offline test isolation, LF fixtures | CFG-001–CFG-017, `tests/unit/test_repository_safety.py` | Implemented for local configuration; live execution not exercised by tests |
| REQ-016 | Verified input gate: evidence-based, not flag-based; structural vs source-verification routing | BUS-007–BUS-010, BUS-016, BUS-017, BUS-022 | Implemented for the documented synthetic scope |
| REQ-017 | `business-policy-v1` rules RULE-001 to RULE-005 | BUS-001–BUS-006, BUS-011, BUS-012, BUS-018–BUS-020 | Implemented as a demonstration policy only; no duplicate, tax, installment, partial-payment, or amendment logic |
| REQ-018 | Structured traceable results; extraction error vs business exception; no approval | BUS-001–BUS-025 | Implemented in memory; no persistence, no review UI, no workflow routing |
| REQ-019 | Verified-only identity; exact vs business duplicate; conflicts; precedence | DUP-001–DUP-012, DUP-021–DUP-023, DUP-026–DUP-028 | Implemented for `dedup-policy-v1`, in memory; no fuzzy vendor matching, no production-grade vendor identity |
| REQ-020 | Idempotency key, canonical fingerprint, replay, key conflict, atomicity | DUP-013–DUP-016, DUP-018, DUP-024, DUP-025 | Implemented in process memory only; not distributed, not persistent, not exactly-once across restarts |
| REQ-021 | Audit evidence, registry failure handling, no overwrite, provider independence, no approval | DUP-011, DUP-012, DUP-017, DUP-019, DUP-020, DUP-025–DUP-027 | Implemented in memory; no audit store |
| REQ-022 | Deterministic state machine over existing components; stage statuses; provider independence | WF-001, WF-028, WF-029, WF-034, WF-035 | Implemented in process memory; no persistence, no web framework, no n8n |
| REQ-023 | `workflow-policy-v1` routing precedence, fail-closed handling, exception categories, retry disposition | WF-001–WF-020, WF-026, WF-030, WF-033 | Implemented as a demonstration policy; no automatic retry |
| REQ-024 | Workflow request fingerprint, replay, key conflicts, recovery after registration | WF-021–WF-025, WF-027, WF-036, WF-038, WF-039 | Implemented in process memory only; ledger and registry are separate stores; not distributed, not exactly-once |
| REQ-025 | Ordered execution evidence, result invariants, review items without approval | WF-020, WF-025, WF-031, WF-032, WF-035, WF-040 | Implemented in memory and persisted by the SQLite ledger (Day 003); no human approval interface |
| REQ-026 | Persistent invoice identity, uniqueness by constraint, exact Decimal | PER-004, PER-008, PER-010, PER-011, PER-012, PER-013, PER-014, PER-033 | Implemented for SQLite, single file, local machine |
| REQ-027 | Persistent deduplication results and replay | PER-012 to PER-014, PER-028, PER-037 | Implemented for SQLite; in-memory registry unchanged |
| REQ-028 | Durable workflow idempotency, conflicts, no provider call on replay, indefinite retention | PER-015 to PER-018, PER-029, PER-033 | Implemented for SQLite; no expiry by design |
| REQ-029 | Persistent executions and ordered events, lossless round trip | PER-005, PER-007, PER-028, PER-031 | Implemented for SQLite |
| REQ-030 | Persistent review items, unique, linked, not duplicated | PER-006, PER-009, PER-015, PER-024 | Implemented for SQLite; no approval interface or queue |
| REQ-031 | Atomic finalization in one SQLite transaction, recheck inside it, no network inside | PER-019 to PER-022, PER-032, PER-035 | Implemented for the SQLite stores sharing one connection; not distributed |
| REQ-032 | Rollback A to F, uncertain commit G, three outcomes distinguished | PER-019 to PER-023, PER-035 | Implemented and tested at seven injected fault points; not complete crash recovery |
| REQ-033 | Restart recovery by reopen and by separate process | PER-004, PER-015, PER-033 | Tested with reopened connections and one separate-process restart on Windows |
| REQ-034 | Integrity: foreign keys, constraints, independent SQL checks, malformed data rejected | PER-009 to PER-011, PER-027, PER-028, PER-036, PER-038 | Implemented and verified by independent SQL |
| REQ-035 | Concurrent submissions with separate connections | PER-024 to PER-026, PER-034 | Tested with threads and separate connections on one machine; provider calls may repeat; no production-scale claim |
| REQ-036 | Schema versioning, migrations, newer schema rejected | PER-001 to PER-003 | Implemented; two migrations (versions 1 and 2) exist |
| REQ-037 | Safe failure mapping, in-memory preserved, no documents stored, no approval, no tracked database files | PER-027, PER-030, PER-031, PER-037, PER-039, PER-040 | Implemented; not a privacy-safe production store |
| REQ-038 | Application factory, injectable configuration, per-request single-thread sessions, domain independent of FastAPI | API-001, API-043, API-047 | Implemented; offline verified (Day 003 Task 002) |
| REQ-039 | Offline simulated default provider, bundled-documents-only catalog, live mode only by server configuration, `.env` not read | API-042, API-048, API-049 | Implemented; offline verified (Day 003 Task 002) |
| REQ-040 | Multipart submission, idempotency header, bounded sizes, content checks, filename and path safety, temporary file cleanup | API-003, API-008, API-009, API-013 to API-020, API-046 | Implemented; offline verified (Day 003 Task 002) |
| REQ-041 | Durable submission through the existing workflow; preserved fields; approval and payment flags false | API-003 to API-007, API-010 to API-012, API-044 | Implemented; offline verified (Day 003 Task 002) |
| REQ-042 | Versioned envelope; outcome and failure to HTTP mapping; fail closed; sanitized errors; uncertain-commit retry instruction | API-004 to API-007, API-010, API-011, API-021 to API-025, API-040, API-045 | Implemented; offline verified (Day 003 Task 002) |
| REQ-043 | Health and persisted read endpoints; pagination; ordering; filters; 404 | API-002, API-026 to API-032 | Implemented; offline verified (Day 003 Task 002) |
| REQ-044 | Metrics from persisted data only | API-039 | Implemented; offline verified (Day 003 Task 002) |
| REQ-045 | Review states, transition table, decision endpoint, optimistic concurrency, atomic decision, immutable evidence | API-033 to API-037, API-044, REV-001 to REV-008 | Implemented; offline verified (Day 003 Task 002) |
| REQ-046 | Migration to schema version 2; version 1 unchanged; existing review items become OPEN | API-038, REV-009 to REV-011 | Implemented; offline verified (Day 003 Task 002) |
| REQ-047 | OpenAPI document and Swagger UI | API-041 | Implemented; offline verified (Day 003 Task 002) |
| REQ-048 | Loopback default, offline API demo, real loopback smoke test | API-050, API-051, `scripts/offline_api_demo.py` | Implemented; offline verified (Day 003 Task 002) |
| REQ-049 | Out-of-scope features absent | API-052 | Implemented; offline verified (Day 003 Task 002) |
| REQ-050 | AWRE stays the decision engine; no duplicated logic in n8n | N8N-002, N8N-007, N8N-023, N8N-027 | Implemented; static and n8n-runtime verified (Day 003 Task 003) |
| REQ-051 | Isolated runtime, loopback only, clean environment, no telemetry | N8N-003, N8N-025, N8N-028 | Implemented; static and n8n-runtime verified (Day 003 Task 003) |
| REQ-052 | Webhook contract, binary and key forwarding, fixed target, rejected inputs, limits | N8N-004 to N8N-006, N8N-015 to N8N-017, N8N-027 | Implemented; n8n-runtime verified (Day 003 Task 003). Day 004 Task 001 replaced the oversized-body limitation with gateway rejection for the cases recorded in the Day 004 verification note. |
| REQ-053 | Structure validation, fail closed, nine-way routing | N8N-007 to N8N-012, N8N-021, N8N-022 | Implemented; n8n-runtime verified (Day 003 Task 003) |
| REQ-054 | Sanitized versioned response; replay and provenance labeling | N8N-007, N8N-012, N8N-024 | Implemented; n8n-runtime verified (Day 003 Task 003) |
| REQ-055 | No automatic retry; same-key guidance; no fabricated success | N8N-013, N8N-014, N8N-018 to N8N-020 | Implemented; n8n-runtime verified (Day 003 Task 003) |
| REQ-056 | No review creation, approval, payment or notification | N8N-023, N8N-026 | Implemented; n8n-runtime verified (Day 003 Task 003) |
| REQ-057 | Exported, sanitized, re-imported and executed workflow | N8N-001, N8N-003, N8N-028 | Implemented; static and n8n-runtime verified (Day 003 Task 003) |
| REQ-058 | Local stack launcher | N8N-025, N8N-028, `scripts/start_local_stack.ps1` | Implemented; launcher checked statically, stack module exercised by the runtime suite and the demo (Day 003 Task 003) |
| REQ-059 | Separated test classes, mutation experiments, SIMULATED demo | all N8N tests, `scripts/offline_n8n_demo.py` | Implemented; default suite, n8n-runtime suite, four mutation experiments and the demo were run (Day 003 Task 003) |
| REQ-060 | Non-destructive n8n workflow update; owner and unrelated state preserved | REL-001 to REL-007 | Implemented; n8n-runtime verified on temporary instances (Day 004 Task 001) |
| REQ-061 | Process identity, stale PID, occupied port, concurrent start, partial cleanup | REL-008, REL-009, REL-011 | Implemented; default-suite verified (Day 004 Task 001) |
| REQ-062 | Trusted local AWRE port; callers cannot choose the destination | REL-010, N8N-027 | Implemented; default-suite verified (Day 004 Task 001) |
| REQ-063 | Confirmed oversized upload is a non-retryable rejection | REL-012 to REL-015 | Implemented; n8n-runtime verified, with the remaining transport limits recorded in the Day 004 verification note (Day 004 Task 001) |
| REQ-064 | Separate contract and invoice provenance from execution evidence | REL-016 to REL-018, REL-020, REL-027 | Implemented; default-suite verified (Day 004 Task 001) |
| REQ-065 | Provenance commits with finalization; failed extraction is not live success | REL-020, REL-025 | Implemented; default-suite verified (Day 004 Task 001) |
| REQ-066 | Schema version 3; historical provenance stays NOT_RECORDED; old checksums unchanged | REL-019, REL-023, REL-024 | Implemented; default-suite verified (Day 004 Task 001) |
| REQ-067 | API distinguishes current server mode from stored provenance; replay keeps original | REL-021, REL-022, REL-028 | Implemented; default-suite verified (Day 004 Task 001) |
| REQ-068 | n8n preserves provenance and does not invent values | REL-026 | Implemented; n8n-runtime verified (Day 004 Task 001) |
| REQ-069 | Separated suites, mutations, honest gates | REL tests, default suite, n8n runtime suite | Implemented; default suite, n8n runtime suite, mutations A to D and the offline demo were run (Day 004 Task 001). Live Gemini remains NOT RUN. Static analysis was run in Day 004 Task 002. |
| REQ-070 | Pinned quality extra separate from runtime and tests | QG-001, `pyproject.toml` | Implemented; tools installed and versions recorded (Day 004 Task 002) |
| REQ-071 | Ruff lint and format without blanket suppression | QG-002 | Implemented; final lint and format checks passed (Day 004 Task 002) |
| REQ-072 | Documented Mypy scope on `src/awre` | QG-003 | Implemented; non-strict Mypy passed (Day 004 Task 002) |
| REQ-073 | Line and branch coverage by package; no trivial coverage tests | QG-004 | Implemented; coverage measured. Coverage does not prove correctness. |
| REQ-074 | Scoped security assessment and dependency audit | QG-005 | Implemented; findings classified in the security assessment |
| REQ-075 | Independent routing, review SQL and upload experiments | QG-006 to QG-008 | Implemented; mutation evidence recorded |
| REQ-076 | Structured operational logging without secrets or document text | QG-009 | Implemented; default-suite verified |
| REQ-077 | Offline benchmark and harness tests | QG-010, QG-011 | Implemented; measured on this Windows host |
| REQ-078 | GitHub Actions CI without secrets or live Gemini | QG-012 | Implemented; published run `50684860029` concluded success (Day 004 Task 002) |
| REQ-079 | Fresh checkout install, tests, analysis, coverage, build, offline demo | verification note | Implemented; fresh working-tree checkout verified (Day 004 Task 002) |
| REQ-080 | Honest PASS / FAIL / NOT RUN / INCOMPLETE gates | verification note | Implemented; gates recorded in the Day 004 Task 002 verification note |
| REQ-081 | Windows-only stack checks remain; Linux skips with a stated limitation | QG-013 | Implemented; Ubuntu CI reported 6 skipped tests (Day 004 Task 002) |
| REQ-082 | Isolated live runtime; owner stack unused; key loaded only by the configuration loader | LIVE-005 | Implemented; Day 004 Task 003 live run used isolated ports and left the owner stack offline |
| REQ-083 | Explicit live opt-in, Gemini mode, no mock fallback, SDK retries at 1 | LIVE-001 | Implemented; harness refused to run without `--live`; adapter keeps retry attempts at 1 |
| REQ-084 | Maximum four generation attempts, counted at the provider boundary | LIVE-002 | Implemented; live run recorded 4 attempts; a fifth attempt is refused offline |
| REQ-085 | Independent expectations recorded before the live run | LIVE-006 | Implemented; expectations file written from source documents before generation |
| REQ-086 | Matching live workflow through n8n | LIVE-007 | Implemented; observed `READY_FOR_HUMAN_REVIEW` and `HUMAN_REVIEW_REQUIRED` |
| REQ-087 | Overbilling live workflow through n8n | LIVE-008 | Implemented; observed `BUSINESS_EXCEPTION` and RULE-004 discrepancy `150.00` |
| REQ-088 | Replay, conflict and restart preserve stored live results | LIVE-009 | Implemented; replay `IDEMPOTENT_REPLAY`, conflict HTTP 409, zero additional generation |
| REQ-089 | Offline restart keeps historical live provenance; independent SQLite audit | LIVE-009 | Implemented; offline replay kept live provenance; integrity and foreign-key checks passed |
| REQ-090 | Live harness safety controls and offline tests | LIVE-001 to LIVE-005, LIVE-010 | Implemented; pytest and CI do not run the live harness |
| REQ-091 | Live latency and reported token usage recorded when observed | verification note | Implemented; two live latencies and provider token fields recorded; no P95 and no cost estimate |
| REQ-092 | Separate reliability from extraction correctness | quality gate | Implemented; Day 004 quality gate records both |
| REQ-093 | Offline defaults; live docs warn about paid usage and contain no credentials | documentation | Implemented; normal stack restored offline |
| REQ-094 | Dashboard served from FastAPI at `/dashboard` using existing API contracts | DASH-001 | Implemented; offline verified |
| REQ-095 | Semantic HTML, CSS and modular JavaScript; no React, CDN or separate frontend server | DASH-001 | Implemented; offline verified |
| REQ-096 | Overview uses actual health and metrics; no fabricated statistics | DASH-002, DASH-003 | Implemented; browser verified |
| REQ-097 | Submission uses the multipart API; HTTP 200 is not business success; safe retry keeps the original key | DASH-006 to DASH-011 | Implemented; browser verified |
| REQ-098 | Workflow history uses API pagination and stored outcomes only | DASH-012, DASH-013 | Implemented; browser verified |
| REQ-099 | Inspector renders stored stages, evidence, provenance and review | DASH-014 to DASH-017 | Implemented; browser verified |
| REQ-100 | Review center uses existing dispositions and expected_version | DASH-018 to DASH-021 | Implemented; browser verified |
| REQ-101 | Invoice registry shows exact decimals; system page does not claim unchecked n8n health | DASH-022 | Implemented; browser verified |
| REQ-102 | Untrusted values rendered safely; no approval or payment interface | DASH-023, DASH-024 | Implemented; browser verified |
| REQ-103 | Wheel includes dashboard assets; default CI stays offline | DASH-027 | Implemented; default suite verified |
| REQ-104 | Keyboard, focus, labels and responsive layout | DASH-025, DASH-026 | Implemented; browser verified |
| REQ-105 | Isolated visual verification; screenshots from a real browser | verification note | Implemented; Chromium screenshots captured |
| REQ-106 | No live Gemini, no `.env` access, offline default stack | verification note | Observed |
| REQ-107 | Dashboard documentation of URL, pages, contracts, tests and limits | verification note | Implemented |
| REQ-108 | Launcher starts loopback AWRE and dashboard; repeated start and occupied ports are explicit | DEMO-001 to DEMO-003 | Implemented |
| REQ-109 | Dashboard-only startup without n8n; documented install versus start | DEMO-004 | Implemented |
| REQ-110 | Isolated product demo with a separate database and no owner-data access | DEMO-005 | Implemented |
| REQ-111 | Demo reset is limited to the owned demonstration environment | DEMO-006 | Implemented |
| REQ-112 | Demo data is created through real application interfaces | DEMO-007 | Implemented |
| REQ-113 | Guided scenarios cover match, overbilling, misread, duplicate, replay, review and retry | DEMO-007 | Implemented |
| REQ-114 | Dashboard explains samples and the two execution paths | DEMO-010 | Implemented |
| REQ-115 | Real browser and webhook verification with independent SQLite checks | DEMO-008, DEMO-009 | Implemented |
| REQ-116 | Real sanitized screenshots; historical evidence preserved | verification note | Implemented |
| REQ-117 | No live Gemini, no `.env` access, offline defaults, simulated demo labeled | verification note | Implemented |
| REQ-118 | Product demonstration guide and two-minute walkthrough | documentation | Implemented |
| REQ-119 | Tests for isolation, reset, owner preservation and scenario correctness | DEMO-005 to DEMO-011 | Implemented |
| REQ-120 | Continuity, CI and repository inventory | PORT-001 to PORT-003 | Implemented |
| REQ-121 | README rewritten as a professional landing page | PORT-004, PORT-005 | Implemented |
| REQ-122 | Three no-API-key startup paths with verified commands | PORT-006 | Implemented |
| REQ-123 | Architecture diagrams of implemented behavior only | PORT-007 | Implemented |
| REQ-124 | Sanitized screenshot gallery from existing evidence | PORT-008 | Implemented |
| REQ-125 | Engineering evidence index without aggregate scores | PORT-009 | Implemented |
| REQ-126 | Professional technical case study | PORT-009 | Implemented |
| REQ-127 | Presentation scripts without a claimed video | PORT-009 | Implemented |
| REQ-128 | Engineering mastery map; Day 006 not started | PORT-009 | Implemented |
| REQ-129 | Release-candidate verification and recorded exit codes | PORT-010 | Implemented |
| REQ-130 | Final quality gates; production readiness not PASS | PORT-011 | Implemented |
| REQ-131 | Version 0.1.0 notes; license not selected by the agent | PORT-012 | Implemented |
| REQ-132 | Security and repository hygiene | PORT-013 | Implemented; confirmed at publication |
| REQ-133 | Publication, tag and GitHub Release only if verified | PORT-014 | Pending publication |
| REQ-134 | Cleanup, owner stack restore and final handoff | PORT-015 | Implemented for owner restore; handoff at publication |
| REQ-135 | No scope expansion, live Gemini, `.env` access, public deploy or Day 006 | verification note | Observed |

## Configuration test identifiers

| ID | Expectation |
| --- | --- |
| CFG-001 | The documented five-line offline `.env` loads to mock provider, live disabled, no key |
| CFG-002 | Comments, blank lines, `export`, quotes, trailing comments, `=` inside values |
| CFG-003 | UTF-8 BOM and CRLF line endings are accepted |
| CFG-004 | Malformed line raises an error with its line number and without the value |
| CFG-005 | Unterminated quote raises an error without the value |
| CFG-006 | Duplicate key raises an error naming the key |
| CFG-007 | Missing `.env` yields offline defaults |
| CFG-008 | Non-blank process environment overrides `.env` |
| CFG-009 | Blank process environment falls back to `.env` |
| CFG-010 | Loading does not mutate `os.environ` |
| CFG-011 | `AWRE_ENV_FILE` selects the file |
| CFG-012 | Key loaded from `.env` is redacted in `repr` |
| CFG-013 | `build_provider()` honours `.env` and defaults to mock |
| CFG-014 | The smoke test refuses without `--live`, without live opt-in in `.env`, and without a key |
| CFG-015 | The smoke test passes `.env` key, model, and timeout to the provider without network access |
| CFG-016 | An invalid `.env` value for a typed setting raises an explicit error |
| CFG-017 | The smoke test prints all six invoice values, including `invoice_date`, offline with a stand-in provider |

## Business validation test identifiers

Business tests run real ingestion, extraction orchestration, semantic verification, and business validation. Only the external provider boundary is replaced by an offline scripted provider whose response is specified in `tests/fixtures/expected/business-scenarios.json`, separate from the source documents and from the expected results.

| ID | Expectation |
| --- | --- |
| BUS-001 | Fully matching contract and invoice give `BUSINESS_RULES_PASSED`; all five rules `PASS` |
| BUS-002 | Overbilling gives `BUSINESS_EXCEPTION`; RULE-004 `FAIL` / `AMOUNT_OVERBILLED`; exact discrepancy recorded |
| BUS-003 | Underbilling gives `BUSINESS_EXCEPTION`; RULE-004 `FAIL` / `AMOUNT_UNDERBILLED`; negative discrepancy recorded |
| BUS-004 | Currency mismatch gives RULE-003 `FAIL`; RULE-004 `BLOCKED`; no conversion |
| BUS-005 | Vendor mismatch gives RULE-002 `FAIL`; a near-match is not accepted |
| BUS-006 | Wrong contract reference gives RULE-001 `FAIL` |
| BUS-007 | Missing required invoice information gives `SOURCE_VERIFICATION_REQUIRED`; every rule `BLOCKED` |
| BUS-008 | Failed source verification (contradicted, ambiguous, failed ingestion, failed extraction) blocks processing |
| BUS-009 | An incorrect AI amount is `SOURCE_VERIFICATION_REQUIRED`; a correct amount that violates the contract is `BUSINESS_EXCEPTION` |
| BUS-010 | An unverified contract blocks processing even when the invoice is verified |
| BUS-011 | Decimal precision is preserved: a 0.01 overbilling is detected exactly; equal values with different scale pass |
| BUS-012 | All relevant rule failures are reported together |
| BUS-013 | Rule results carry evidence references with document ID, hash, page, span, quote, and verification run |
| BUS-014 | Results are provider-independent |
| BUS-015 | Passing business rules never sets financial approval or payment action |
| BUS-016 | Invalid associations (same document, swapped roles, wrong kind, inconsistent identity) give `VALIDATION_FAILED` |
| BUS-017 | A successful status flag cannot bypass missing or inconsistent verification evidence |
| BUS-018 | Vendor normalization is documented and not fuzzy |
| BUS-019 | Amount comparison uses `Decimal` equality and records the signed discrepancy |
| BUS-020 | A currency mismatch never triggers conversion: RULE-004 is `BLOCKED` whether or not the numeric amounts are equal |
| BUS-021 | The business package imports no provider SDK, parser, persistence, or workflow module |
| BUS-022 | Original extracted values are preserved and inputs are not mutated |
| BUS-023 | Report invariants: outcome is consistent with rule statuses; approval flags cannot be set |
| BUS-024 | The offline demo is reproducible, labels its output simulated, and shows the extraction-error versus business-exception distinction |
| BUS-025 | Invalid source verification yields an explicit `BLOCKED` report with named findings and never an unhandled `KeyError`; a defective gate or incomplete verified view is reported as `VERIFIED_VIEW_INCOMPLETE`, not as an exception or a pass |

## Deduplication test identifiers

| ID | Check |
| --- | --- |
| DUP-001 | A new verified invoice is `NEW_INVOICE` and registered (registry size 1) |
| DUP-002 | The identical file submitted twice under different keys is `EXACT_FILE_DUPLICATE`; size stays 1 |
| DUP-003 | Identical bytes under different filenames are `EXACT_FILE_DUPLICATE` |
| DUP-004 | A different file with the same business identity and equivalent data is `BUSINESS_DUPLICATE` (including a PDF export of the same invoice) |
| DUP-005 | The same identity with a conflicting amount is `CONFLICTING_DUPLICATE` |
| DUP-006 | The same identity with a conflicting currency is `CONFLICTING_DUPLICATE` |
| DUP-007 | The same invoice ID from a different vendor is `NEW_INVOICE` |
| DUP-008 | The same vendor with a different invoice ID is `NEW_INVOICE` |
| DUP-009 | A missing verified business identity is `VERIFICATION_REQUIRED`; nothing is registered |
| DUP-010 | Failed source verification, including a damaged verified view, is `VERIFICATION_REQUIRED` and never an unhandled exception; the AI-claimed identity is not registered |
| DUP-011 | An existing record cannot be overwritten, by the service or directly through the registry |
| DUP-012 | Duplicate and conflict reports carry traceable evidence and references to the existing record |
| DUP-013 | The same key and the same request is a replay of the original result |
| DUP-014 | The same key with a different request is `IDEMPOTENCY_CONFLICT` |
| DUP-015 | A different key with the same business identity runs business duplicate detection |
| DUP-016 | A replay does not increase the registry size and does not mutate it |
| DUP-017 | Registry failures are `DEDUPLICATION_FAILED`, leave no partial state, and do not consume the key |
| DUP-018 | Check-and-register is atomic under concurrent in-memory submissions |
| DUP-019 | Execution is provider-independent; the package imports no provider or storage modules |
| DUP-020 | No report carries financial approval or a payment action |
| DUP-021 | Precedence: an identical registered file is never a new invoice; it wins over identity analysis |
| DUP-022 | Normalization: case and whitespace variants match; comma and suffix variants do not (no fuzzy matching) |
| DUP-023 | Each compared field (contract reference, currency, amount, date) independently produces a conflict |
| DUP-024 | Invalid idempotency keys are rejected before any registry access |
| DUP-025 | Non-terminal results do not consume the key; retrying after a correction works |
| DUP-026 | Report invariants are enforced by the model |
| DUP-027 | Registry contract: uniqueness and rollback |
| DUP-028 | Failed ingestion (no fingerprint exists) and non-invoice documents are `VERIFICATION_REQUIRED` and are not recorded |
| DUP-029 | The offline demo is reproducible, labels its output simulated, and shows the registry size after each operation |

## Workflow test identifiers

Expected routing outcomes are written in the test source and in `tests/fixtures/expected/business-scenarios.json`, independently of the workflow code. Every test runs the real ingestion, extraction orchestration, semantic verification, business validation, deduplication, and workflow routing. Only the provider boundary and explicitly injected fault boundaries are replaced.

| ID | Check |
| --- | --- |
| WF-001 | A fully valid contract and invoice are `READY_FOR_HUMAN_REVIEW`; the invoice is registered; one review item exists |
| WF-002 | Genuine overbilling is `BUSINESS_EXCEPTION`; the business report is preserved |
| WF-003 | Genuine underbilling is `BUSINESS_EXCEPTION` |
| WF-004 | A currency mismatch is `BUSINESS_EXCEPTION` and the amount rule is blocked |
| WF-005 | A vendor mismatch is `BUSINESS_EXCEPTION` |
| WF-006 | A contract reference mismatch is `BUSINESS_EXCEPTION` |
| WF-007 | A schema-valid incorrect AI extraction is `SOURCE_VERIFICATION_REQUIRED`; business rules and deduplication do not run; nothing is registered |
| WF-008 | Fabricated evidence is `SOURCE_VERIFICATION_REQUIRED`; nothing is registered |
| WF-009 | Missing required information is `SOURCE_VERIFICATION_REQUIRED` with `MISSING_INFORMATION` |
| WF-010 | Ambiguous source evidence is `SOURCE_VERIFICATION_REQUIRED` with `AMBIGUOUS_EVIDENCE` |
| WF-011 | An invalid contract is `PROCESSING_FAILED`; no provider call, nothing registered |
| WF-012 | An invalid invoice is `PROCESSING_FAILED`; nothing registered |
| WF-013 | A provider timeout is `RETRYABLE_FAILURE` |
| WF-014 | A provider rate limit is `RETRYABLE_FAILURE` |
| WF-015 | A provider authentication failure is `PROCESSING_FAILED`, not retryable, intervention required |
| WF-016 | A malformed provider response is `PROCESSING_FAILED` with `INVALID_PROVIDER_RESPONSE` |
| WF-017 | An exact-file duplicate is `DUPLICATE_BLOCKED`; no second record and no second review item |
| WF-018 | A business-level duplicate is `DUPLICATE_BLOCKED` |
| WF-019 | A conflicting duplicate is `DUPLICATE_CONFLICT`; the original record is unchanged |
| WF-020 | A business exception and a duplicate conflict are both preserved in the result and the review item |
| WF-021 | The same key and the same request is an idempotent replay referencing the original execution |
| WF-022 | The same key with a different invoice is `IDEMPOTENCY_CONFLICT` |
| WF-023 | The same key with a different contract is `IDEMPOTENCY_CONFLICT` |
| WF-024 | The same key under a different business, deduplication, or workflow policy version is `IDEMPOTENCY_CONFLICT` |
| WF-025 | A replay creates no invoice record and no review item |
| WF-026 | A registry failure is `RETRYABLE_FAILURE` and never a success outcome; nothing is stored |
| WF-027 | A failure after registration is retryable and recovers without a second record and with exactly one review item |
| WF-028 | Invalid state transitions are rejected explicitly |
| WF-029 | Blocked and skipped stages are never marked completed |
| WF-030 | An unknown component outcome fails closed to `PROCESSING_FAILED` |
| WF-031 | Evidence references the correct document identities and component references |
| WF-032 | State transition evidence is ordered, consecutive, and consistent |
| WF-033 | Retry eligibility and intervention are explicit for every exception category |
| WF-034 | Execution is provider-independent; the package imports no provider, framework, database, or n8n modules |
| WF-035 | No result, event, or review item carries financial approval or a payment action |
| WF-036 | Concurrent submissions with the same key create exactly one record, one ledger entry, and one review item |
| WF-037 | A document that changes between the identity check and processing fails closed |
| WF-038 | Non-terminal results are not stored and do not consume the key |
| WF-039 | A replay and a key conflict make no provider call (observed with a counting provider) |
| WF-040 | The offline workflow demo is reproducible, labels its output simulated, and reports registry size and review item count per step |

## Persistence test identifiers

Expected rows, counts, and outcomes are written as literals in the tests or come from the JSON fixtures. Persistence is verified with independent SQL through a separate, fresh read-only connection that does not use the stores under test. Transaction tests use real SQLite files in temporary directories; only the provider and the named fault points are replaced. Every restart test closes the connections and constructs new service instances.

| ID | Check |
| --- | --- |
| PER-001 | A new database is created with the expected tables (the five version 1 data tables plus the migration record, and, since Day 003 Task 002, the two review tables), the expected indexes, and the latest schema version (2) |
| PER-002 | Repeated initialization is safe and changes nothing |
| PER-003 | A newer schema, a tampered migration record, and a foreign non-AWRE database are rejected without being modified |
| PER-004 | A registered invoice survives closing and reopening, with the same values |
| PER-005 | A workflow terminal result persists and reloads equal |
| PER-006 | A review item persists, is linked to its execution, and reloads equal |
| PER-007 | Events persist in order with consecutive sequence numbers and reload in order |
| PER-008 | Decimal values round-trip exactly, including trailing zeros and more than two decimal places |
| PER-009 | Foreign keys are enforced on every connection, including a deferred one checked at commit |
| PER-010 | A second record with the same business identity is rejected by the database itself |
| PER-011 | A second record with the same content hash is rejected by the database itself |
| PER-012 | An exact-file duplicate is classified after a reopen and registers nothing |
| PER-013 | A business duplicate is classified after a reopen and registers nothing |
| PER-014 | A conflicting duplicate is classified after a reopen, names the conflict, and leaves the original record unchanged |
| PER-015 | The same key and request replay the stored result after a reopen, with no second review item |
| PER-016 | The same key with a different invoice is an idempotency conflict after a reopen |
| PER-017 | The same key with a different contract is an idempotency conflict after a reopen |
| PER-018 | The same key under a different policy version is an idempotency conflict after a reopen |
| PER-019 | A failure at fault points A and B leaves no persisted row |
| PER-020 | A failure at fault points C and D leaves no persisted row |
| PER-021 | A failure at fault point E leaves no persisted row |
| PER-022 | A failure at fault point F leaves no persisted row and is reported as rolled back |
| PER-023 | A failure at fault point G is reported as uncertain, the rows are committed, and a retry replays them without duplicates |
| PER-024 | Concurrent identical requests with one key store one execution, one invoice, and one review item |
| PER-025 | Concurrent different requests with one key store one execution and report the others as conflicts |
| PER-026 | Concurrent different keys with one invoice identity register one invoice and block the others |
| PER-027 | Database failures map to explicit failure results and never to success |
| PER-028 | Malformed or inconsistent stored data is rejected when loaded |
| PER-029 | A replay after a reopen makes no provider call |
| PER-030 | In-memory behavior is preserved when no finalization boundary is configured |
| PER-031 | No stored row, result, or review item carries an approval or payment action |
| PER-032 | No provider or network call happens while a write transaction is open |
| PER-033 | A separate operating-system process restart replays a result committed by another process |
| PER-034 | Lock contention beyond the busy timeout is an explicit, bounded failure |
| PER-035 | Each fault point A to G yields the documented outcome class and the documented persisted state |
| PER-036 | `integrity_check` and `foreign_key_check` are clean after the workloads |
| PER-037 | The in-memory and SQLite backends give the same routing outcomes for the same scenarios |
| PER-038 | Hostile text in stored values is handled by parameterized SQL and round-trips |
| PER-039 | Database files, journals, and WAL files are ignored by Git |
| PER-040 | Domain, routing, and workflow modules do not import `sqlite3` |
| PER-041 | The offline persistence demo runs on a temporary database with simulated extraction, matches the expected table written as literals, is reproducible, and leaves nothing behind |

## API contract (Day 003 Task 002, REQ-038 to REQ-049)

This section is the acceptance contract the API tests are written against. The tests state these values as literals; they are not computed by the API code.

### Envelope

Success: `{"api_version": "v1", "data": ...}`; lists add `"page": {"limit", "offset", "total", "next_offset"}`. Error: `{"api_version": "v1", "error": {"code", "message", "retryable", "details"}}`, plus a `"workflow"` summary when a workflow ran. `retry_with_same_request` appears in `details` for every retryable submission failure.

### HTTP mapping for `POST /api/v1/workflows`

| Condition | HTTP | Code |
| --- | --- | --- |
| `READY_FOR_HUMAN_REVIEW`, `SOURCE_VERIFICATION_REQUIRED`, `BUSINESS_EXCEPTION`, `DUPLICATE_BLOCKED`, `DUPLICATE_CONFLICT`, `IDEMPOTENT_REPLAY` | 200 | none; the workflow outcome is in `data.outcome` |
| `IDEMPOTENCY_CONFLICT` | 409 | `IDEMPOTENCY_KEY_CONFLICT` |
| `RETRYABLE_FAILURE`, provider timeout | 503 | `PROVIDER_TIMEOUT` |
| `RETRYABLE_FAILURE`, provider rate limit | 503 | `PROVIDER_RATE_LIMITED` |
| `RETRYABLE_FAILURE`, provider unavailable | 503 | `PROVIDER_UNAVAILABLE` |
| `RETRYABLE_FAILURE`, write lock not acquired | 503 | `DATABASE_BUSY` |
| `RETRYABLE_FAILURE`, transaction rolled back or store failure | 503 | `TRANSACTION_ROLLED_BACK` or `STORAGE_FAILURE_RETRYABLE` |
| `RETRYABLE_FAILURE`, commit outcome uncertain | 503 | `COMMIT_OUTCOME_UNCERTAIN` |
| `PROCESSING_FAILED`, ingestion: unsupported format | 415 | `UNSUPPORTED_DOCUMENT_FORMAT` |
| `PROCESSING_FAILED`, ingestion: file too large | 413 | `FILE_TOO_LARGE` |
| `PROCESSING_FAILED`, ingestion or business input invalid (empty, not UTF-8, malformed or encrypted PDF, no text, page limit) | 422 | `DOCUMENT_INVALID` or `DOCUMENT_STRUCTURALLY_INVALID` |
| `PROCESSING_FAILED`, provider authentication | 502 | `PROVIDER_AUTHENTICATION_FAILED` |
| `PROCESSING_FAILED`, provider configuration, offline mode (document not in the bundled catalog) | 422 | `DEMO_DOCUMENT_NOT_SUPPORTED` |
| `PROCESSING_FAILED`, provider configuration, Gemini mode | 502 | `PROVIDER_CONFIGURATION_ERROR` |
| `PROCESSING_FAILED`, invalid provider response | 502 | `PROVIDER_INVALID_RESPONSE` |
| `PROCESSING_FAILED`, any other or unknown outcome | 500 | `WORKFLOW_PROCESSING_FAILED` |
| `Idempotency-Key` header missing or invalid | 422 | `IDEMPOTENCY_KEY_REQUIRED`, `IDEMPOTENCY_KEY_INVALID` |
| missing or invalid form field, invalid query parameter | 422 | `REQUEST_VALIDATION_FAILED` |
| malformed multipart body, extra fields, too many files | 400 | `MALFORMED_REQUEST` |
| request body over the limit | 413 | `REQUEST_TOO_LARGE` |
| a file over the per-file limit | 413 | `FILE_TOO_LARGE` |
| file type not supported by content, or extension, content and declared type disagree | 415 | `UNSUPPORTED_DOCUMENT_FORMAT`, `DOCUMENT_TYPE_MISMATCH` |
| empty file | 422 | `DOCUMENT_EMPTY` |
| unknown persisted resource | 404 | `RESOURCE_NOT_FOUND` |
| unknown route, wrong method | 404, 405 | `NOT_FOUND`, `METHOD_NOT_ALLOWED` |
| review decision with a stale expected version | 409 | `REVIEW_VERSION_CONFLICT` |
| review decision not allowed from the current state | 409 | `REVIEW_TRANSITION_INVALID` |
| database busy or unavailable on a read or a review decision, including a storage failure that rolled a decision back | 503 | `DATABASE_BUSY`, `DATABASE_UNAVAILABLE` |
| stored data that fails validation when loaded | 500 | `STORED_DATA_INVALID` |
| unexpected internal failure | 500 | `INTERNAL_ERROR` |

### Review transition table

| From | `ACKNOWLEDGE` | `REQUEST_CORRECTION` | `CLOSE_CASE` |
| --- | --- | --- | --- |
| `OPEN` | `ACKNOWLEDGED` | `CORRECTION_REQUESTED` | `CLOSED` |
| `ACKNOWLEDGED` | not allowed | `CORRECTION_REQUESTED` | `CLOSED` |
| `CORRECTION_REQUESTED` | `ACKNOWLEDGED` | not allowed | `CLOSED` |
| `CLOSED` | not allowed | not allowed | not allowed |

A new review item starts at `OPEN`, version 1. Each recorded decision increases the version by 1. The check order is: unknown review item (404), stale expected version (409), invalid transition (409).

### Pagination, order and filters

`limit` defaults to 50, minimum 1, maximum 200; `offset` defaults to 0, minimum 0. Lists are in ascending creation order (oldest first), so new rows never move earlier pages. Filters: workflows by `outcome`; invoices by `invoice_id` and `currency`; reviews by `state` and `routing_outcome`. An unknown filter value is a 422.

### Metric definitions

All values are counts of persisted rows read in one snapshot: stored workflow executions in total and per stored routing outcome, registered invoice records, review items in total and per review state, review decisions in total, and open review cases (state not `CLOSED`). Replays, idempotency conflicts, rejected and failed submissions, provider calls and latencies are not stored and are therefore not reported.

## API test identifiers

Expected values are literals written in the tests. Persisted side effects are verified with independent read-only SQL, never through the stores under test. Tests use the real FastAPI application through an HTTP test client, real SQLite files in temporary directories and the real workflow components; only the extraction provider and named fault points are replaced.

| ID | Check |
| --- | --- |
| API-001 | The factory builds independent applications; startup initializes the schema; a newer-schema database fails startup explicitly |
| API-002 | `/health` reports status, mode and schema version, and calls no provider |
| API-003 | A valid contract and invoice produce 200, `READY_FOR_HUMAN_REVIEW`, a review item and persisted rows |
| API-004 | A genuine overbilling invoice produces 200 `BUSINESS_EXCEPTION` with the discrepancy preserved |
| API-005 | A wrong simulated extraction produces 200 `SOURCE_VERIFICATION_REQUIRED` and no registered invoice |
| API-006 | An exact duplicate under a new key produces 200 `DUPLICATE_BLOCKED` and no new invoice or review item |
| API-007 | A conflicting duplicate produces 200 `DUPLICATE_CONFLICT` with a review item and the original record unchanged |
| API-008 | A missing `Idempotency-Key` produces 422 `IDEMPOTENCY_KEY_REQUIRED` and no side effect |
| API-009 | An invalid key produces 422 `IDEMPOTENCY_KEY_INVALID` and no side effect |
| API-010 | The same key and request produce 200 `IDEMPOTENT_REPLAY` referencing the original execution |
| API-011 | The same key with a different request produces 409 `IDEMPOTENCY_KEY_CONFLICT` and no side effect |
| API-012 | A replay and a key conflict make no provider call |
| API-013 | An unsupported document format is 415 with no side effect |
| API-014 | An invalid or corrupted document is rejected (415 or 422) with no side effect |
| API-015 | An empty document is 422 `DOCUMENT_EMPTY` |
| API-016 | A file over the per-file limit is 413 `FILE_TOO_LARGE` and is not processed |
| API-017 | A request over the total limit is 413 `REQUEST_TOO_LARGE` and is not processed |
| API-018 | A misleading, absent or chunked body length cannot bypass the limits |
| API-019 | Malicious filenames and path traversal never reach a path outside the request's temporary directory and are sanitized in responses |
| API-020 | Temporary files are removed after successful and failed requests |
| API-021 | A provider timeout is 503 `PROVIDER_TIMEOUT`, retryable, and consumes no key |
| API-022 | A provider authentication failure is 502 `PROVIDER_AUTHENTICATION_FAILED`, non-retryable, with no provider message |
| API-023 | A busy database is 503 `DATABASE_BUSY`, retryable, with nothing stored |
| API-024 | An uncertain commit is 503 `COMMIT_OUTCOME_UNCERTAIN` with the retry-same-key instruction, and the retry replays the committed result |
| API-025 | An unexpected internal error is 500 `INTERNAL_ERROR` with no exception text, path or SQL in the body |
| API-026 | Workflow history lists stored executions in the documented order with the documented fields |
| API-027 | Workflow detail exposes stages, events, reason codes, business findings and duplicate evidence |
| API-028 | An unknown persisted resource is 404 `RESOURCE_NOT_FOUND` |
| API-029 | Pagination bounds and filters are enforced and the order is stable across pages and new inserts |
| API-030 | Invoice history returns exact decimal amounts and registered identities |
| API-031 | The review queue lists review items with their state and version, and filters by state |
| API-032 | Review detail exposes the original item, the current state and the decision history |
| API-033 | A valid transition updates the state, increments the version and records one decision event |
| API-034 | An invalid transition is 409 `REVIEW_TRANSITION_INVALID` with no change |
| API-035 | A stale version is 409 `REVIEW_VERSION_CONFLICT` with no change; concurrent decisions record exactly one |
| API-036 | A failure between the decision insert and the state update rolls back both |
| API-037 | Decision history persists across a restart, in order, with the previous and new states |
| API-038 | A version 1 database migrates to version 2 in place; existing review items become OPEN version 1; no data is lost |
| API-039 | Metrics equal independently counted persisted rows and report no unrecorded statistics |
| API-040 | No response, log line or OpenAPI document contains a secret, an absolute path or a SQL statement |
| API-041 | The OpenAPI document describes every endpoint, schema, error and the idempotency header; `/docs` is served |
| API-042 | No request field, header or query parameter can change the provider mode or enable live execution |
| API-043 | Concurrent requests use separate sessions on separate threads, and the event loop stays responsive during processing |
| API-044 | Review actions never change the stored `financial_approval` or `payment_action` values, the workflow result, or the invoice records |
| API-045 | An unknown or unsupported component outcome is a server error, never a 200 success; every routing outcome has a documented mapping |
| API-046 | Extra multipart fields and files, and an excessive number of parts, are refused |
| API-047 | Domain, routing, workflow and persistence modules do not import FastAPI; `awre.api` and the dashboard presentation package may |
| API-048 | The API in offline mode and its tests do not read any `.env` file |
| API-049 | The offline catalog matches the bundled documents; unknown documents are refused, not fabricated |
| API-050 | The launcher binds to `127.0.0.1` by default and refuses a non-loopback host without an explicit acknowledgement |
| API-051 | The offline API demo runs on a temporary database, matches the literal expectations, stops its server and leaves nothing behind |
| API-052 | No route exists for approval, payment, webhooks, notifications or caching |

## Review test identifiers

| ID | Check |
| --- | --- |
| REV-001 | The transition table equals the literal table above for every state and disposition |
| REV-002 | The pure decision plan rejects a stale version before an invalid transition and returns the new state and version |
| REV-003 | The reviewer note is bounded and control characters are refused |
| REV-004 | A decision for an unknown review item is an explicit not-found error |
| REV-005 | The store records the decision and the state change in one transaction |
| REV-006 | Decision history is append-only: the database refuses an update or a delete |
| REV-007 | The database stores no reviewer identity claim and no approval or payment flag other than zero |
| REV-008 | Review decisions leave the workflow result, review item and invoice rows byte-identical |
| REV-009 | The version 1 migration checksum is unchanged |
| REV-010 | A database created by the version 1 migration alone upgrades to version 2 with data preserved |
| REV-011 | A review item inserted after the upgrade starts OPEN at version 1 by the same transaction |

## n8n integration test identifiers (Day 003 Task 003, REQ-050 to REQ-059)

Class: **S** = static inspection of the exported JSON (not runtime verification); **R** = actual n8n runtime execution against real FastAPI and SQLite with only the extraction boundary replaced. The default suite runs S tests; R tests run only with `pytest -m n8n_runtime`.

| ID | Class | Check |
| --- | --- | --- |
| N8N-001 | S | The exported workflow is valid JSON with the expected top-level shape |
| N8N-002 | S | The nodes and connections form the documented graph; every branch reaches the responder |
| N8N-003 | S | No credentials, instance or account identifiers, execution data, private paths or secrets are exported |
| N8N-004 | R | Multipart documents reach AWRE as the stored contract and invoice |
| N8N-005 | R | The SHA-256 of both byte sequences seen by AWRE equals the sent bytes (including non-ASCII bytes and CRLF) |
| N8N-006 | R | The Idempotency-Key received by AWRE equals the key sent, unchanged |
| N8N-007 | R | A valid pair is routed to the human-review branch with the existing review item reference |
| N8N-008 | R | An HTTP 200 BUSINESS_EXCEPTION is routed to the business-exception branch, never the normal one |
| N8N-009 | R | An HTTP 200 SOURCE_VERIFICATION_REQUIRED is routed to the source-verification branch |
| N8N-010 | R | An exact duplicate under a new key is DUPLICATE_BLOCKED and routed to the stop branch |
| N8N-011 | R | A conflicting duplicate is DUPLICATE_CONFLICT and routed to the conflict branch |
| N8N-012 | R | An idempotent replay is labeled a stored result and references the original execution |
| N8N-013 | R | A reused key with different documents is IDEMPOTENCY_CONFLICT (HTTP 409, not retryable) |
| N8N-014 | R | A changed contract under the same key is detected by AWRE and nothing is changed |
| N8N-015 | R | A missing document or extra part is rejected without a backend call that stores anything |
| N8N-016 | R | A missing or invalid key is rejected and AWRE stores nothing |
| N8N-017 | R | Oversized uploads are refused (AWRE limit effective) and what n8n itself does is observed and recorded |
| N8N-018 | R | An unavailable backend returns retryable guidance with the same-key instruction and no fabricated success |
| N8N-019 | R | An injected retryable failure is routed to the retry branch; the same-key retry then succeeds |
| N8N-020 | R | An uncertain commit is routed as retryable-uncertain and repeating the same request returns the stored result |
| N8N-021 | R | An unknown outcome from the backend is rejected (fail closed) |
| N8N-022 | R | Invalid JSON, a wrong envelope version, missing fields and non-false approval flags are rejected |
| N8N-023 | R | The workflow creates no review item and registers no extra invoice (row counts verified in SQLite) |
| N8N-024 | R | A replay makes no extra provider call |
| N8N-025 | R | AWRE and n8n listen on loopback only (verified from the listening sockets) |
| N8N-026 | R | No approval, payment or notification is produced; every response says both flags are false |
| N8N-027 | S+R | The only outbound target is the fixed AWRE URL; caller-supplied URLs, paths and overrides are not honored |
| N8N-028 | R | The sanitized artifact imports into the pinned n8n, activates and executes end to end |

## Reliability hardening test identifiers (Day 004 Task 001, REQ-060 to REQ-069)

Class: **S** = static or default-suite check that does not need n8n; **R** = actual n8n runtime on a temporary instance; **D** = default suite with real SQLite and the API.

| ID | Class | Check |
| --- | --- | --- |
| REL-001 | R | An existing n8n owner survives a workflow update |
| REL-002 | R | An unrelated workflow remains after the AWRE workflow is updated |
| REL-003 | R | The updated published workflow, not only the draft, serves requests |
| REL-004 | R | A failed import preserves the previous published workflow and account state |
| REL-005 | R | A failed publication preserves the previous published workflow |
| REL-006 | R | The hash marker is updated only after successful runtime verification |
| REL-007 | R | Repeated startup with an unchanged workflow is safe |
| REL-008 | S | A stale or reused PID does not stop an unrelated process |
| REL-009 | S | An occupied port is rejected and the listener stays up |
| REL-010 | S | An alternate AWRE port is applied only to the trusted local import, or rejected |
| REL-011 | S | A partial startup failure stops only the processes that start created |
| REL-012 | R | A confirmed oversized request is rejected with HTTP 413 or an explicit size rejection |
| REL-013 | R | That rejection is not retryable and is not `BACKEND_UNAVAILABLE` |
| REL-014 | R | A rejected oversized upload creates no invoice, workflow or review record |
| REL-015 | R | A genuine backend outage remains retryable |
| REL-016 | D | A new execution persists provenance |
| REL-017 | D | Contract and invoice provenance are stored separately |
| REL-018 | D | Simulated extraction is labeled simulated |
| REL-019 | D | A historical row without provenance returns `NOT_RECORDED` |
| REL-020 | D | A failed extraction is not stored as successful live execution |
| REL-021 | D | A replay returns the original stored provenance |
| REL-022 | D | Changing the current server mode does not rewrite stored provenance |
| REL-023 | D | A version 2 database migrates to version 3 with existing rows preserved |
| REL-024 | D | Version 1 and version 2 migration checksums are unchanged |
| REL-025 | D | A rolled-back finalization leaves no provenance row |
| REL-026 | R | The n8n response provenance matches the AWRE response |
| REL-027 | D | Provenance contains no secret, header, raw response or source document |
| REL-028 | D | Approval and payment flags remain false |

## Engineering quality test identifiers (Day 004 Task 002, REQ-070 to REQ-081)

| ID | Expectation |
| --- | --- |
| QG-001 | Quality extra installs pinned Ruff, Mypy, coverage, pytest-cov, Bandit and pip-audit |
| QG-002 | Ruff lint and format checks pass without blanket suppressions |
| QG-003 | Mypy checks `src/awre` under the documented configuration |
| QG-004 | Default suite coverage is measured and any threshold comes from the baseline |
| QG-005 | Security tools and dependency audit results are classified |
| QG-006 | Router and result invariants are observed independently |
| QG-007 | Review SQL version guard and uniqueness constraint are exercised on SQLite |
| QG-008 | Ingestion and API upload limits reject oversized synthetic input |
| QG-009 | Workflow logs omit document text and private paths |
| QG-010 | Benchmark writes results and checks scenario correctness |
| QG-011 | Benchmark percentile helpers are deterministic |
| QG-012 | CI configuration exists and does not require secrets |
| QG-013 | Windows-only stack tests skip on other platforms with a stated reason |
| QG-014 | Secrets and runtime artifacts stay untracked |

## Verification test identifiers

| ID | Expectation |
| --- | --- |
| VER-001 | Correct invoice extraction is verified within supported scope |
| VER-002 | Correct contract extraction is verified within supported scope |
| VER-003 | Schema-valid incorrect amount is rejected |
| VER-004 | Fabricated evidence is not verified |
| VER-005 | Real quote supporting the wrong field is rejected |
| VER-006 | Subtotal confused with total is detected |
| VER-007 | Correct amount with wrong currency is detected |
| VER-008 | Missing required field requires review |
| VER-009 | Evidence from another document is rejected |
| VER-010 | Mismatched document hash is rejected |
| VER-011 | Incorrect evidence page is detected |
| VER-012 | Nonexistent evidence page is rejected |
| VER-013 | Actual source offsets are derived correctly |
| VER-014 | Repeated ambiguous evidence requires review |
| VER-015 | Conflicting totals require review |
| VER-016 | Supported monetary formatting is verified |
| VER-017 | Ambiguous monetary formatting is not certified |
| VER-018 | Numeric substring mismatch is detected |
| VER-019 | Unsupported layout is `UNVERIFIABLE` |
| VER-020 | Missing currency remains explicit |
| VER-021 | Untrusted instructions remain inert |
| VER-022 | Original AI claim is unchanged after contradiction |
| VER-023 | Provider failure cannot yield a verified document |
| VER-024 | Incomplete required-field verification prevents a fully verified outcome |
| VER-025 | Verification is provider-independent |
| VER-026 | Successful verification does not approve or pay |
| VER-027 | Reason codes and source evidence are accurate and traceable |

## Extraction test identifiers

EXT-001 through EXT-027 remain as defined in Task 003. EXT-028 covers unexpected provider exceptions.

## Ingestion test identifiers

ING-001 through ING-018 remain as defined in Task 002.
