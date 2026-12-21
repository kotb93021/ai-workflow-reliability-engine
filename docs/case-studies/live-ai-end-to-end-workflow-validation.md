# Case study: live AI end-to-end workflow validation

Date: 2026-12-21. Task: Day 004 Task 003.

This case study records one controlled live experiment. Documents were synthetic. The sample is two workflow submissions. It is not evidence of general extraction accuracy.

Evidence: `docs/verification/evidence/day-004-live-e2e.json`. Independent expectations: `tests/fixtures/expected/live-end-to-end-expectations.json`.

## Environment

Windows 10.0.26300, PowerShell, CPython 3.12.10. Isolated loopback services: AWRE `127.0.0.1:18080`, n8n `127.0.0.1:18678`. The owner's offline stack stayed on `127.0.0.1:8000` and `127.0.0.1:5678` during the live run. The live API used process-scoped Gemini mode and model `gemini-3.8-flash`. The key was loaded from the ignored local `.env` and was not printed.

A metadata lookup returned `models/gemini-3.8-flash` with `generateContent`. That lookup was not a generation request. The Gemini adapter keeps SDK retry attempts at 1. The provider boundary recorded 4 generation attempts. No fifth attempt was made.

## Independent expectations

Expectations were written from the source documents and the existing expected-value fixtures before the live requests.

| Document | Identity | Amount | SHA-256 |
| --- | --- | --- | --- |
| Contract | CTR-1001, Northwind Demo Supplies LLC, USD | 1250.00 | `36794e0fe187e0543d27609bf2778e85aaf28c034e49acf3c42d5c85b0fa4ab7` |
| Matching invoice | INV-2001, CTR-1001, USD | 1250.00 | `1d190bee37bdbab323bc9d92d6ee0c15a2890a9f86da69e579c4c5d728e0d7f2` |
| Overbilling invoice | INV-2002, CTR-1001, USD | 1400.00 | `8d4a025e32504216adcc474e08368580ce69efc90319e89c544adb6b638288c2` |

One isolated database was used because the invoice identities differ. Idempotency keys were `live-d4t3-a` and `live-d4t3-b`.

## Experiment A: matching workflow

The matching pair was submitted through the isolated n8n webhook.

Observed:

- HTTP 200 from n8n
- AWRE outcome `READY_FOR_HUMAN_REVIEW`
- Automation status `HUMAN_REVIEW_REQUIRED`
- Business outcome `BUSINESS_RULES_PASSED`
- Deduplication `NEW_INVOICE`
- Review item `OPEN`
- `financial_approval` false, `payment_action` false
- Two generation attempts
- End-to-end latency 12425.156 ms
- Workflow duration 10774 ms

Extracted contract fields matched the independent expectations: CTR-1001, Northwind Demo Supplies LLC, Contoso Example Buyer Ltd, 2026-01-15, USD, 1250.00, Net 30.

Extracted invoice fields matched: INV-2001, Northwind Demo Supplies LLC, 2026-02-01, USD, 1250.00, CTR-1001.

RULE-001 through RULE-005 passed. RULE-004 expected and observed 1250.00. Business-rule evidence recorded the compared fields as `VERIFIED`. Source-verification stages completed.

The uploaded document ids observed by the API were the content hashes, not the fixture labels `SYN-CONTRACT-001` and `SYN-INVOICE-001`.

## Experiment B: overbilling workflow

The overbilling pair was submitted through the same isolated webhook with a different key.

Observed:

- HTTP 200 from n8n
- AWRE outcome `BUSINESS_EXCEPTION`
- Automation status `BUSINESS_EXCEPTION_REVIEW_REQUIRED`
- RULE-004 `FAIL`, reason `AMOUNT_OVERBILLED`
- Expected value `1250.00`, observed value `1400.00`, discrepancy `150.00`
- Invoice amount extracted as `1400.00` and verified against the source quote `Total Amount: 1400.00`
- Contract amount extracted as `1250.00` and verified against `Total Contract Value: 1250.00`
- Deduplication `NEW_INVOICE`
- Review item `OPEN`
- Two generation attempts
- End-to-end latency 8937.64 ms
- Workflow duration 7605 ms

The exception is a business discrepancy after successful extraction and source verification. It is not an extraction error.

## Provenance and replay

Both fresh executions recorded provider `gemini`, execution mode `live`, simulated false, configured and response model `gemini-3.8-flash`, and `successful_live_execution` true.

Replay of experiment A with the original key and identical documents returned `IDEMPOTENT_REPLAY` and automation status `REPLAY_OF_STORED_RESULT`. Generation attempts stayed at 4. A different invoice under the same key returned HTTP 409 `IDEMPOTENCY_KEY_CONFLICT`. Generation attempts stayed at 4.

The isolated API was then restarted in offline mode against the same database. Health reported mode `offline` and simulated true. Replay again returned `IDEMPOTENT_REPLAY`. Current server mode was `offline`. Stored provenance remained the original live Gemini record.

Database counts before and after replay were unchanged: 2 invoice records, 2 workflow executions, 18 workflow events, 2 review items, 2 review states, 4 provenance rows. `PRAGMA integrity_check` returned `ok`. Foreign-key check returned no rows. Invoice amounts were stored as text `1250.00` and `1400.00`.

## Latency and tokens

| Document | Prompt | Output | Total |
| --- | --- | --- | --- |
| Experiment A contract | 317 | 271 | 875 |
| Experiment A invoice | 314 | 238 | 820 |
| Experiment B contract | 317 | 271 | 763 |
| Experiment B invoice | 320 | 238 | 750 |

Total tokens were not equal to prompt plus output. No other token category was reported. Cost was not estimated.

Workflow event `elapsed_ms` is cumulative from workflow start. It is not a separate per-document extraction timer. These live timings are separate from the Day 004 Task 002 offline benchmark. Two samples are not a P95.

## Distinction from earlier simulated experiments

Earlier Day 003 and Day 004 n8n experiments used the labeled offline simulation. This run used real Gemini generation through the isolated live API. The owner's normal stack remained offline.

## Limitations

- Two synthetic workflows are not a general accuracy study.
- The API and webhook remain unauthenticated and loopback-only.
- Per-document extraction duration was not separately recorded.
- The live database was deleted after sanitized evidence was written.
- No financial approval or payment was performed.
