# Case study: an API contract that does not lie about an AI workflow

Day 003 Task 002. All documents, vendors and amounts are synthetic. Extraction in this case study is the labeled offline simulation, not a live model.

## The problem

By the end of Day 003 Task 001 the engine could ingest two documents, extract and verify their fields, apply business rules, classify duplicates, route the result and commit everything atomically. Wrapping that in HTTP looks like plumbing, but it is where reliable systems usually become unreliable, because HTTP offers three cheap ways to tell comforting lies:

1. **`200 OK` for everything the server managed to answer.** An overbilled invoice, a rolled-back write and a crashed provider all become "success" with a message in the body that nobody reads.
2. **A retry that does something new.** A client that times out will retry. If the retry is a new execution it pays for another provider call and may register a second record.
3. **A transport limit that is only advisory.** A "maximum upload size" that is checked after the framework has buffered the body is not a limit.

## Design decisions and what each one prevents

### The status code answers "did the request work", the body answers "what did the workflow decide"

A workflow that finds an overbilling is a *successful request with a bad finding*: 200 with `outcome = BUSINESS_EXCEPTION`. A workflow that could not reach a decision is an *error*: 503 with a stable `code` and `retryable = true`. The OpenAPI description states that 200 does not mean the invoice is correct. The mapping is a table in code (`awre.api.outcomes`) that **fails closed**: an outcome that has no entry is a 500.

Mutation experiment C proves why this matters. With the error branch replaced by a success envelope labeled `READY_FOR_HUMAN_REVIEW`, a document the simulated provider did not recognize returned **HTTP 200 `READY_FOR_HUMAN_REVIEW`** while the database held **zero rows**: a human would have been told a review item exists when none does. 18 tests failed.

### An unknown commit outcome is not a failure and not a success

The nastiest case is the one where the commit may have happened and the response was lost (fault point G from Task 001). The API answers 503 `COMMIT_OUTCOME_UNCERTAIN` with an instruction to resend the same request with the same `Idempotency-Key`. API-024 observes both halves: the rows *were* committed, and the retry returns `IDEMPOTENT_REPLAY` with no provider call and no second record.

### Idempotency is a header, not an option

`Idempotency-Key` is required, validated by the engine's own validator, and never trimmed or normalized. Same key and same documents replays; same key and a changed invoice or contract is a 409. A conflict makes no provider call and writes nothing (API-011, API-012).

### Size limits are counted, not trusted

The body limit is a small ASGI middleware that counts the bytes that actually arrive. Three tests attack it: an honestly oversize body, a body whose `Content-Length` lies, and a chunked body with no length. Experiment A then removed the limit to see what the tests protect (below).

### Filenames are display text, never paths

A hostile name such as `..\..\evil.txt` or `NUL.txt` is sanitized for display only. The bytes are written to an application-generated name in a per-request directory that is removed after the request, including after every kind of failure (API-020). The type of a file is decided from its bytes, so a PDF renamed to `.txt` is a mismatch, not a text document.

### A review decision is a case event, never an approval

A person can acknowledge, request correction of, or close a review case. That is an append-only event; the recommendation and the evidence are never touched (API-044 compares every original table before and after). Two reviewers acting on the same version cannot both succeed: the second receives 409 with the current version and state. See ADR-020.

## A wrong extraction is demonstrated, not claimed

The offline provider is a closed catalog keyed by document hash. One entry, `api-demo-misread-total-001.txt`, is deliberately wrong: the simulated model says the total is `9999.00` while the document says `1250.00`. Through the API this yields `SOURCE_VERIFICATION_REQUIRED` and a review item, with the contradicted evidence in the reason codes. A genuine overbilling (`INV-2002`, 1400.00 against a 1250.00 contract limit) yields `BUSINESS_EXCEPTION`. Same HTTP status, different outcome and category: the distinction between "the AI misread the document" and "the document is wrong" survives the HTTP boundary.

## Controlled mutation experiments

Each experiment changed the code on purpose, ran the API test files (185 tests at the time), and used an independent probe to look at the database. All five modified files were restored and their SHA-256 hashes compared with the recorded originals. Full detail is in `docs/verification/day-003-task-002.md`.

| Experiment | Change | Tests failed | What the probe saw |
| --- | --- | --- | --- |
| A1 | total body limit disabled | 5 | a 30,000-byte file was still refused (413) by the per-file check, with the code `FILE_TOO_LARGE` instead of `REQUEST_TOO_LARGE`; no rows |
| A2 | total and per-file limits disabled | 7 | the ingestion layer's own limit still refused both files (413); no rows |
| B1 | stale-version check removed | 6 | a stale decision was **accepted** (200): the review went `OPEN -> ACKNOWLEDGED -> CORRECTION_REQUESTED -> ACKNOWLEDGED`, version 4, three decisions, from a caller that believed version 1 |
| B2 | B1 plus the `UPDATE ... WHERE version` guard removed | 6 | identical to B1: the guard is not independently exercised |
| B3 | only the `UPDATE` guard removed | 0 | all 64 tests in the three review test files pass: the guard is redundant while the pure check exists |
| C1 | failed workflow returned as a success | 18 | HTTP 200 `READY_FOR_HUMAN_REVIEW`, zero rows stored |

Honest reading: the tests detect every mutation, but experiment A shows that "tests failed" and "the system became unsafe" are different things. With the body limit gone the system stayed safe only because two later layers still refused the file; the tests caught the loss of the *specified contract* (the code and the early refusal), and the redundancy was only visible because the probe looked at the database.

## What this does not show

- It does not show extraction accuracy: the simulated provider replays five known documents.
- It does not show the live Gemini mode working through the API; that mode was never called.
- It is not authentication, authorization, rate limiting or a production deployment guide. The API is local and unauthenticated by design.
- Metrics are counts of persisted rows. Latency, replays, rejected requests and provider call counts are not stored, so they are not reported.

## Takeaways

1. Put the decision in the body and keep the status code for the transport and the request. Write the mapping as data and make "unknown" a loud error.
2. Retries must be safe by construction. The only honest answer to an unknown commit is "repeat the identical request".
3. Count bytes; never trust a header that the client controls.
4. Treat file names, notes and document text as untrusted display data.
5. Record what a human did as an event next to the evidence, never over it, and make a stale read a conflict rather than a silent overwrite.
6. When a protection fails a mutation test, look at the data to learn whether the system was actually exposed, and record which layers are redundant.
