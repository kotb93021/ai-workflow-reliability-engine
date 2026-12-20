# Case study: valid evidence with a wrong AI claim

Date of execution: 2026-12-20. Host clock reported `Sun Dec 20 03:22:44 AM UTC 2026`, which is 5:22 AM Africa/Cairo (UTC+2).

These cases use controlled simulated provider responses. They do not claim that a live Gemini model produced the incorrect extractions.

## Experiment 1: genuine total quote, wrong extracted amount

### Fixture and expected value

- Fixture: `samples/invoices/matching-invoice-001.txt`
- Independently specified total: `1250.00` from `tests/fixtures/expected/verification-matching-invoice-001.json`
- Labeled source line: `Total Amount: 1250.00`
- Observed quote offsets: start `143`, end `164`, page `1`

### Simulated extraction

The mock scenario `incorrect_amount` returned a schema-valid invoice. That payload is a controlled simulated provider response from `src/awre/extraction/providers/mock_responses.py`.

Observed:

- extracted total: `9999.00`
- candidate quote: `Total Amount: 1250.00`
- quote exists in the source
- extraction status: `succeeded`

The value `9999.00` is structurally valid. The cited quote is genuine. The extracted amount is not the source total.

### Verifier outcome

Observed through the foundation pipeline:

- field status: `CONTRADICTED`
- reason code: `VALUE_CONTRADICTED`
- independently observed source value: `1250.00`
- foundation outcome: `REVIEW_REQUIRED`
- `financial_approval`: `False`

Evidence existence is not enough: the quote is present, and the extracted amount still contradicts the source total.

## Experiment 2: subtotal extracted as total

This is the VER-005/VER-006 scenario required by Task 005. The observed demo and E2E-008 run used VER-006: the simulated provider extracted the subtotal as the total.

### Fixture and expected value

- Fixture: `samples/invoices/ver-b-subtotal-fees-total-001.txt`
- Independently specified subtotal: `1800.00`
- Independently specified total: `2100.00`
- Genuine subtotal quote: `Subtotal: 1800.00`

### Simulated extraction

A controlled simulated provider response claimed:

- `total_amount`: `1800.00`
- quote: `Subtotal: 1800.00`

The quote exists in the source. The value is structurally valid. The field meaning is wrong: the quote supports the subtotal, not the total.

### Verifier outcome

Observed:

- field status: `CONTRADICTED`
- reason code: `SUBTOTAL_USED_AS_TOTAL`
- extracted value: `1800.00`
- independently observed source total: `2100.00`
- foundation outcome: `REVIEW_REQUIRED`

Evidence existence would only show that `Subtotal: 1800.00` is in the document. Semantic field support requires the quote to belong to the total label and the value to match the independently parsed total.

VER-005 remains the related case where the extracted total happens to equal `2100.00` but the cited quote is still the subtotal. That claim also fails, with `EVIDENCE_MISMATCH` / `SUBTOTAL_USED_AS_TOTAL`.

## Test and mutation evidence

- `VER-003` and `E2E-007` check the `1250.00` / `9999.00` experiment.
- `VER-005`, `VER-006`, and `E2E-008` check genuine evidence that does not support the total field.
- Task 004 Mutation A temporarily accepted a field whenever the quote existed. `VER-005` and `VER-006` then failed with exit code `1`. After restoration, those tests passed again.

## Scope and limitations

- Only documented labeled synthetic layouts are in scope.
- This is not a universal hallucination detector.
- The incorrect extractions are simulated provider responses, not live Gemini hallucinations.
- No live Gemini verification was run.
- No cross-document invoice-to-contract business check was run.
- No financial approval or payment action exists.
