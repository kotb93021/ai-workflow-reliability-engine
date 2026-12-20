# Case study: AI extraction error versus business discrepancy

Date of execution: 2026-12-20. Command: `.\.venv\Scripts\python.exe scripts\offline_business_validation_demo.py` (exit code `0`).

**All AI outputs in this case study are simulated.** They come from the offline `ScriptedMockProvider` (`provider: mock-scripted`, `mode: mock`, `mock_generated: True`). They are not Gemini output, and no live API request was made. Ingestion, extraction orchestration, schema validation, semantic verification, and business validation all ran for real; only the provider boundary was replaced.

## Question

An invoice looks wrong. Is the model wrong, or is the invoice wrong? The two need different handling:

- A model error is an extraction reliability problem. The invoice has not been judged at all.
- A genuine discrepancy is a business exception. The data is trustworthy, and the vendor's document disagrees with the contract.

## Shared contract

`samples/contracts/valid-contract-001.txt`: contract `CTR-1001`, vendor `Northwind Demo Supplies LLC`, currency `USD`, `Total Contract Value: 1250.00`. The independent expected values are in `tests/fixtures/expected/`. The scenario specification is `tests/fixtures/expected/business-scenarios.json` (scenarios H and I), kept separate from the source documents.

## Scenario 1: the AI extracts the wrong amount

Invoice: `samples/invoices/matching-invoice-001.txt`. Its source line is `Total Amount: 1250.00`, which equals the contract. The invoice is fine.

The simulated AI claimed `total_amount = 9999.00`. The payload is schema-valid and cites a genuine quote from the document.

Observed:

| Item | Observed |
| --- | --- |
| amount the AI claimed | `9999.00` |
| amount observed in the source | `1250.00` |
| field verification status | `CONTRADICTED` (`VALUE_CONTRADICTED`) |
| invoice foundation outcome | `REVIEW_REQUIRED` |
| contract foundation outcome | `VERIFIED_WITHIN_SUPPORTED_SCOPE` |
| business outcome | `SOURCE_VERIFICATION_REQUIRED` |
| RULE-001 to RULE-004 | `BLOCKED` (`BLOCKED_BY_INPUT_GATE`) |
| RULE-005 | `BLOCKED` (`REQUIRED_INFORMATION_INCOMPLETE`) |
| gate findings | `VERIFICATION_NOT_VERIFIED`, `FOUNDATION_OUTCOME_NOT_VERIFIED`, `EVIDENCE_CONTRADICTED` (invoice `total_amount`) |
| `may_continue_workflow` / `human_review_required` | `False` / `True` |
| `financial_approval` / `payment_action` | `False` / `False` |

Classification: **extraction reliability problem**. No amount rule ran, so no `AMOUNT_OVERBILLED` result exists. The report does not accuse the vendor of anything. The original extracted value `9999.00` is preserved in the report's `invoice_extracted_values`, so a reviewer can see what the AI claimed.

If the unverified value had been compared anyway, the arithmetic would have produced an apparent overbilling of `9999.00 - 1250.00 = 8749.00`. That comparison was **not** run. It illustrates what the gate prevents: a false vendor accusation created by a model mistake.

## Scenario 2: the AI is correct, the invoice violates the contract

Invoice: `samples/invoices/amount-discrepancy-invoice-001.txt`. Its source line is `Total Amount: 1400.00`, which does not equal the contract's `1250.00`.

The simulated AI extracted `1400.00` faithfully.

Observed:

| Item | Observed |
| --- | --- |
| amount the AI claimed | `1400.00` |
| amount observed in the source | `1400.00` |
| field verification status | `VERIFIED` (`VERIFIED_AGAINST_SOURCE`) |
| invoice / contract foundation outcome | `VERIFIED_WITHIN_SUPPORTED_SCOPE` / `VERIFIED_WITHIN_SUPPORTED_SCOPE` |
| business outcome | `BUSINESS_EXCEPTION` |
| RULE-001 | `PASS` `CONTRACT_REFERENCE_MATCHES` (`CTR-1001`) |
| RULE-002 | `PASS` `VENDOR_MATCHES` |
| RULE-003 | `PASS` `CURRENCY_MATCHES` (`USD`) |
| RULE-004 | `FAIL` `AMOUNT_OVERBILLED`, expected `1250.00`, observed `1400.00`, discrepancy `150.00` |
| RULE-005 | `PASS` `REQUIRED_INFORMATION_COMPLETE` |
| `may_continue_workflow` / `human_review_required` | `False` / `True` |
| `financial_approval` / `payment_action` | `False` / `False` |

Classification: **business exception**. The extracted data is verified, so the rules ran, and exactly one failed with an exact signed discrepancy.

## Contrast

| | Scenario 1 | Scenario 2 |
| --- | --- | --- |
| Extracted total | `9999.00` (wrong) | `1400.00` (correct) |
| Source total | `1250.00` | `1400.00` |
| Contract total | `1250.00` | `1250.00` |
| Who is wrong | the extraction | the invoice |
| Business outcome | `SOURCE_VERIFICATION_REQUIRED` | `BUSINESS_EXCEPTION` |
| Amount rule | `BLOCKED` | `FAIL` (`AMOUNT_OVERBILLED`, `150.00`) |
| Next human action | re-extract or inspect the source document | dispute the invoice with the vendor |

The demo printed `distinction observed: yes`.

Both cases route to human review, and in both cases the workflow does not continue. What differs is the recorded reason, which determines who acts next and what they do.

## Other scenarios observed

`scripts/offline_business_validation_demo.py --all` (exit code `0`) ran all thirteen synthetic scenarios, A to M, and printed these outcomes: A and M `BUSINESS_RULES_PASSED`; B, C, D, E, F, I, K, L `BUSINESS_EXCEPTION`; G, H, J `SOURCE_VERIFICATION_REQUIRED`. Automated tests check each outcome against the independently specified expectations in `business-scenarios.json` (see `docs/verification/day-002-task-001.md`).

## Test and mutation evidence

- Scenarios H and I run as parametrized integration tests. BUS-024 checks that the demo output contains the distinction and the simulated label.
- Mutation A (RULE-004 forced to pass) and Mutation B (gate forced to report no findings) both made tests fail and were restored. Details are in `docs/verification/day-002-task-001.md`.

## Scope and limitations

- The wrong extraction in Scenario 1 is scripted. This study does not show how often a real model makes such errors.
- The case covers one contract and two synthetic invoices. It is not evidence of general accuracy.
- The verifier supports only the documented labeled synthetic layouts.
- The business policy is a demonstration policy: exact amount equality only, no tolerance, taxes, installments, partial payments, duplicates, or amendments.
- Nothing here approves payment. `financial_approval` and `payment_action` remain `False`.
