# Case study: beyond file-hash duplicate detection

Date of execution: 2026-12-20.

All extraction results in this case study are **simulated** by an offline scripted provider (`mock-scripted`, `mock_generated=True`). They are not Gemini output. The documents are synthetic. The registry is in memory and was discarded when the process ended. Nothing here shows general accuracy or production readiness.

## Question

A content hash proves that two files are byte-identical. It does not prove that two files describe different invoices. Which duplicates does a hash-only check miss, and what does it cost to use verified business identity as well?

## Setup

`python scripts/offline_deduplication_demo.py` submits eight documents through the real ingestion, extraction orchestration, schema validation, semantic verification, business gate, and deduplication service. Only the provider is replaced. Expected classifications are written in the script independently of the service, which compares them with the observed ones and exits non-zero on any mismatch.

Business identity (`dedup-policy-v1`) is the pair of the independently **verified** vendor name and the independently **verified** invoice ID, after Unicode/whitespace/case normalization for the vendor and trim/whitespace normalization for the ID. The amount is not part of the identity, so the same invoice with a changed amount is a conflict rather than a new invoice.

## Observed results with business identity (implemented behavior)

| Step | Input | Classification | Idempotency | Registry size after |
| --- | --- | --- | --- | --- |
| 1 | `matching-invoice-001.txt`, key 1 | `NEW_INVOICE` | `FIRST_EXECUTION` | 1 |
| 2 | Same file, key 2 | `EXACT_FILE_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 3 | Same bytes, different filename | `EXACT_FILE_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 4 | Same invoice exported as PDF (different bytes) | `BUSINESS_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 5 | Same identity, total `1300.00` instead of `1250.00` | `CONFLICTING_DUPLICATE` | `FIRST_EXECUTION` | 1 |
| 6 | Step 1 again with key 1 | `NEW_INVOICE`, replayed | `REPLAYED` | 1 |
| 7 | Different file with key 1 | `IDEMPOTENCY_CONFLICT` | `KEY_CONFLICT` | 1 |
| 8 | A different invoice (`INV-2002`) from the same vendor | `NEW_INVOICE` | `FIRST_EXECUTION` | 2 |

The conflict in step 5 is reported field by field: `total_amount: existing=1250.00 candidate=1300.00`. Every report in the run carried `financial_approval=False` and `payment_action=False`. The summary line reported that all steps matched the independent expectations.

Reading the table:

- Steps 2 and 3 show that the filename is ignored; identity is the content.
- Step 4 is the case a hash cannot see: the bytes differ (`9cf1599b8416a7e4…` against `1d190bee37bdbab3…`) but the verified vendor and invoice ID agree and all compared values are equal.
- Step 5 is not "the same invoice" and not "a new invoice". It needs a person to decide which amount is right, so it is flagged, not registered, and not silently dropped.
- Step 6 changed nothing: same key plus same request returned the stored decision with a fresh execution ID and the original execution ID, and the registry stayed at 1.
- Step 7 refused to treat a different request as a replay of the first one. The first record was left in place.

## The same demo with hash-only matching (controlled experiment)

For the verification record, the single line that looks up the registered business identity was replaced by `None` (Mutation A, restored byte-identically afterwards). The same demo was rerun.

| Step | With business identity | Hash-only mutant | Registry size (mutant) |
| --- | --- | --- | --- |
| 2, 3 | `EXACT_FILE_DUPLICATE` | `EXACT_FILE_DUPLICATE` | 1 |
| 4 | `BUSINESS_DUPLICATE` | `DEDUPLICATION_FAILED` (`RecordExistsError`) | 1 |
| 5 | `CONFLICTING_DUPLICATE` | `DEDUPLICATION_FAILED` (`RecordExistsError`) | 1 |
| 6, 7, 8 | unchanged | unchanged | 1, 1, 2 |

Observed: the mutant demo's summary reported that the steps did **not** match the independent expectations. Exact-file duplicates were still caught because the hash is still checked, but the PDF export and the conflicting amount were misdiagnosed.

Important qualification: in this implementation the registry itself enforces uniqueness of the identity, so even the mutant did not register a second record; it failed with an explicit registry error. That is why the mutant shows `DEDUPLICATION_FAILED` and not two records. A hash-only variant using a registry **without** a uniqueness constraint was not run, so this case study does not claim to show a double registration. What the experiment shows is narrower: without the business-identity check, the system cannot tell a re-export from a conflicting invoice, and reports a failure rather than the correct diagnosis.

## What this does and does not show

Shown:

- A file hash alone is insufficient to name the duplicates that matter in invoice processing; verified business identity adds the re-export and conflict cases.
- Only independently verified vendor and invoice ID are used. When a claimed field is missing or not verified, the service returns `VERIFICATION_REQUIRED` and registers nothing, so a wrong AI claim cannot create or poison an identity (tests DUP-009, DUP-010, DUP-028, and Mutation C).
- Idempotency is a separate concern from duplication. A key identifies a request; the fingerprint decides whether a repeated key is a replay or a conflict.

Not shown or not claimed:

- Behavior on real invoices, real scanning noise, or real vendor naming variation. `Northwind Demo Supplies, LLC` and `Northwind Demo Supplies LLC` are different identities in this policy; fuzzy matching is deliberately absent.
- Persistence, distribution, or exactly-once processing. The registry is process-local, in memory, and guarded by one lock.
- Handling of corrected or reissued invoices; there is no supersession rule, so they surface as conflicts for a person.
- Any approval or payment. Registration means "seen".
- Live Gemini behavior. The provider output is scripted.
