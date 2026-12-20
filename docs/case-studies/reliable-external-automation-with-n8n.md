# Case study: reliable external automation with n8n

Day 003 Task 003. All documents are synthetic. Extraction in the running stack is the labeled offline simulation. The automation is a local prototype. It is not a production integration.

## The problem

AWRE can already decide a contract and invoice pair and expose that decision over HTTP. The next request is usually "let an automation tool pick the documents up and do something with the result". That step is where a reliable engine is easy to weaken, because the automation tool can:

1. Treat every HTTP 200 as a normal success. A business exception is HTTP 200.
2. Retry with a new idempotency key. The engine then sees a new request, and only duplicate detection stands between that retry and a second interpretation of the same invoice.
3. Accept an outcome it does not understand, or an approval flag that is not false.
4. Re-implement the checks the engine already owns, and then disagree with them.

## What the workflow is allowed to do

The n8n workflow receives `contract` and `invoice`, requires an `Idempotency-Key`, forwards both byte sequences and the same key to `POST http://127.0.0.1:8000/api/v1/workflows`, and routes the reply. It does not read the documents. AWRE remains the decision engine. Native nodes do the transport and the branching. Three short Code nodes check request structure, check reply structure, and assemble the versioned response.

```mermaid
flowchart LR
    Caller --> Webhook
    Webhook --> Gate[Structure check]
    Gate -->|rejected| Response
    Gate -->|accepted| AWRE
    AWRE --> Validate[Reply structure check]
    Validate --> Route[Named branch]
    Route --> Response
```

## What the experiments showed

The control run of the real n8n suite passed 99 of 99 tests. Each mutation below was applied to a copy of the workflow. The committed file's SHA-256 stayed `751b5b931040aebb9c7c3736ed6e1ec6dbc71d157a6ceea0e22625cbf7056b8e`.

**Routing every HTTP 200 to human review.** Seven tests failed. A hand-run business exception still returned AWRE outcome `BUSINESS_EXCEPTION`, and the database stored `BUSINESS_EXCEPTION`, but the automation answered on the `HUMAN_REVIEW` branch. The engine stayed correct. The caller was told the wrong next action. That is why HTTP status and business outcome are separate fields, and why `BUSINESS_EXCEPTION` has its own branch.

**Generating a new key on every submission.** Sixteen tests failed. Repeating the same caller key stored two different keys. The second call returned `DUPLICATE_BLOCKED`, not `IDEMPOTENT_REPLAY`. One invoice record and one review item remained, because AWRE's duplicate detection classified the resubmission. Idempotent replay did not protect this case: the keys were different. A client that invents a key after a timeout does not get a replay. It gets a new request.

**Treating an unknown outcome as success.** Eight tests failed. A stub reply with outcome `APPROVED` was answered as `HUMAN_REVIEW_REQUIRED`. No AWRE safeguard applies when the backend reply is not AWRE's. The fail-closed check is the protection.

**Dropping the approval-flag check.** Six tests failed. A stub reply with `financial_approval` true was routed to human review. AWRE's database already refuses a stored approval flag other than 0. The workflow check is a second line, aimed at a reply AWRE did not produce.

These four experiments are the whole mutation record. They are not a measurement of the suite in general.

## What the demonstration showed

The offline demo executed the imported workflow against a real AWRE process. A valid pair created one invoice record, one workflow row and one review item. An overbilling returned HTTP 200 and the business-exception branch. A misread total required source verification and registered nothing. An exact duplicate stopped processing and created no review item. A replay returned the stored result and changed no counts. The same key with a different invoice returned HTTP 409 and changed nothing. Stopping AWRE returned retry guidance with the same key, and repeating that request after AWRE came back stored exactly one row. After a restart the database held 2 invoice records, 6 workflow rows and 5 review items, all still `OPEN`, with no review decision.

The demo printed 78 passed checks and exited 0. It is labeled SIMULATED.

## What this does not provide

The webhook has no authentication. The services listen on loopback only. Nothing is approved, paid or sent. An oversized body can be reported as a backend connection failure when AWRE refuses the request before reading it. Provider mode is not stored with historical AWRE records, so a replay does not claim a historical provider mode. Live Gemini was not called.
